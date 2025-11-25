# EMO-36: Core Memory Pending Row QA

1. Launch the dashboard (`npm run dev` in `web`), authenticate, and open a companion.
2. Navigate to Companion Settings → Memory tab.
3. Add a unique core memory (e.g., "Manual QA remembers you") and observe the list updates immediately with a "Syncing..." badge.
4. Without refreshing, wait up to 10 seconds and confirm the badge disappears while the entry remains.
5. Refresh the tab; verify the core memory persists and editing/deleting controls remain available.
