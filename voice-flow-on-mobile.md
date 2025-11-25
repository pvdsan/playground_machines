# Voice Flow on Mobile – Implementation Plan

## Context Snapshot
- **Frontend hooks**: `web/src/hooks/usePublicVoiceSession.ts` orchestrates session creation and WebSocket control, while `web/src/hooks/useWebSocketAudio.ts` wraps `wavtools` to capture and playback raw PCM.
- **Server endpoints**: `server/app/routers/public_companions.py` exposes `POST /public/companions/{slug}/sessions/voice`, returning a session payload with `ws_url`, and `server/app/routers/sessions.py` owns the `/sessions/ws/{id}` WebSocket handling plus OpenAI/CARTESIA pipelines.
- **Audio pipeline today**:
  - Capture: `WavRecorder` (AudioWorklet) → 24 kHz (OpenAI) / 16 kHz (STT pipeline) PCM16 chunks.
  - Transport: browser sends `Int16Array.buffer` frames directly over the websocket.
  - Playback: `WavStreamPlayer` (AudioWorklet) resamples to device output rate.
- **Mobile behavior**:
  - iOS Safari succeeds because it exposes `AudioWorklet` (iOS ≥14.5) and handles the sample-rate conversion tolerably.
  - Chrome/Firefox on iOS fail during `audioContext.audioWorklet.addModule(...)` (WKWebView bug), leading to `Failed to start voice session` in `usePublicVoiceSession`.
  - Android Chrome/Firefox and desktop browsers currently succeed with the worklet path.

## Goals
1. Support voice capture/playback across iOS Safari, iOS Chrome/Firefox (WKWebView), Android Chrome/Firefox, and desktop Chrome/Safari/Firefox without changing the server-side expectations (16 kHz / 24 kHz PCM payloads, session pipeline).
2. Preserve the existing PCM format and rate (no server schema changes) while adding fallback capture/playback paths when AudioWorklet APIs are unavailable or unstable.
3. Improve diagnostics so we can see capability failures and sample-rate mismatches in production telemetry.

## Workstreams

### 1. Capability Detection & Telemetry
- Add a capability probe in `useWebSocketAudio`:
  - `supportsAudioWorklet = typeof AudioWorkletNode !== 'undefined' && 'audioWorklet' in AudioContext.prototype`.
  - Attempt `audioContext.audioWorklet.addModule(...)` with a timeout; on rejection, record an `audioEngine = 'worklet-unavailable'` state.
- Emit structured logs via PostHog (or existing analytics) noting browser UA, engine selected, and failures.
- Bubble clear user-facing copy (e.g., `Voice mode using compatibility audio engine`) from `usePublicVoiceSession` when fallback engages.

### 2. Dual Audio Engine Abstraction
- Introduce `PublicVoiceAudioEngine` interface:
  ```ts
  interface PublicVoiceAudioEngine {
    initialize(): Promise<void>; // after user gesture (ensures context.resume)
    start(onChunk: (pcm: Int16Array) => void): Promise<void>;
    pause(): Promise<void>;
    resume(): Promise<void>;
    stop(): Promise<void>; // drop buffers, keep stream
    close(): Promise<void>; // release devices/context
    readonly engineId: 'worklet' | 'script-processor';
  }
  ```
- Implement `WorkletAudioEngine` using current `WavRecorder`/`WavStreamPlayer` flow (no behavioral change).
- Implement `ScriptProcessorAudioEngine` fallback:
  - Use `navigator.mediaDevices.getUserMedia({ audio: true })` to get the stream.
  - Create `AudioContext` (defer to user gesture) and `createScriptProcessor` with buffer size 2048/4096.
  - Convert incoming `Float32Array` to `Int16Array` and resample to expected sample rate via existing `resampleInt16` helper; maintain 16 kHz (STT) or 24 kHz (OpenAI) to keep server contract.
  - Playback: if AudioWorklet unavailable, use `ScriptProcessorNode` output or `MediaSource` + `SourceBuffer` to queue PCM audio (still 16/24 kHz) via `AudioBufferSourceNode`.
- Update `useWebSocketAudio` to select engine based on probe and expose `engineId` to callers.

### 3. User-Gesture Gating & Context Lifecycle
- Ensure first tap on `VoiceSessionControls` triggers `initialize()` before the REST call:
  - `await audioEngine.initialize();`
  - `await audioContext.resume();` (important for WKWebView where contexts start suspended).
- Only after initialization succeeds should we call `/public/companions/{slug}/sessions/voice`.
- Cache the `audioWorklet` module load so repeated sessions reuse the same resolved promise (reduces iOS Safari load latency).

### 4. Sample-Rate Guardrails
- After mic activation, inspect `track.getSettings().sampleRate` vs `audioContext.sampleRate`.
- If they diverge, log a warning + analytics event (`sample_rate_mismatch`), but continue using `resampleInt16` to normalize to expected rate before sending chunks.
- Collect metrics to see how often WKWebView returns 44.1 kHz microphone streams; adjust resample buffer sizes if we observe drift.

### 5. UI & Messaging
- In `public-companion-experience.tsx`, surface:
  - Banner when fallback engine is active (iOS Chrome) stating “Voice is running in compatibility mode; expect slightly higher latency.”
  - Specific error copy when audio initialization fails due to unsupported browser (prompt to switch to Safari or desktop).
- Ensure voice toggle respects fallback availability; if no engine works, disable the voice button and default to text.

### 6. QA & Diagnostics
- Build a hidden diagnostic route (e.g., `/companion/[slug]/voice-diagnostics`) showing:
  - Detected engine, sample rates, permission status, last audio chunk timestamp.
  - Buttons to start/stop capture and playback loopback.
- Test matrix:
  - iOS Safari (latest stable & beta), iOS Chrome, iOS Firefox.
  - Android Chrome/Firefox.
  - Desktop Chrome/Safari/Firefox.
- Capture console logs to verify:
  - Worklet path success on Safari.
  - Fallback path activation on iOS Chrome/Firefox.
  - No regressions on Android or desktop.

### 7. Rollout & Documentation
- Behind a feature flag (`NEXT_PUBLIC_VOICE_FALLBACK`), enable fallback in staging, monitor telemetry, then promote to production.
- Update `sharing_implementation_plan.md` and `sharing_todo.md` with:
  - Current status of the fallback rollout.
  - Any follow-up tasks (e.g., consider `MediaStreamTrackProcessor` once widely supported).
- Document troubleshooting steps for support (how to identify fallback vs unsupported, recommended browsers) in `docs/` (or add a new section to the sharing guide).

## Open Questions / Follow-Ups
- **Playback fallback**: Evaluate whether `ScriptProcessorNode` introduces audible latency; if unacceptable, consider bundling a smaller PCM player (e.g., `PCMPlayer`) tailored for latency-sensitive playback.
- **Future Blink-on-iOS builds**: Monitor Apple’s evolving policies (EU Blink entitlement). The capability probe should automatically pick up new engine support without code changes.
- **Analytics granularity**: Decide whether to log raw UA strings or normalized categories to avoid PII concerns.

## Acceptance Criteria
- Voice sessions succeed (start, capture audio, stream PCM, receive playback) on iOS Chrome using the fallback engine without modifying server-side pipelines.
- iOS Safari & Android browsers retain existing performance.
- User sees actionable messaging when the browser does not support any capture path.
- Telemetry confirms engine selection per session and surfaces sample-rate mismatches.
- Documentation updated so future contributors understand the dual-engine architecture.
