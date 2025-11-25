'use client';

type Props = {
  engagement: string[];
  setEngagement: (v: string[]) => void;
  risk: string[];
  setRisk: (v: string[]) => void;
  q: string;
  setQ: (v: string) => void;
  showSearch?: boolean;
};

const ENGAGEMENT_OPTIONS = [
  { id: 'not_engaged', label: 'Not Engaged' },
  { id: 'engaged', label: 'Engaged' },
  { id: 'very_engaged', label: 'Very Engaged' },
];

const RISK_OPTIONS = [
  { id: 'no_risk', label: 'No Risk' },
  { id: 'some_risk', label: 'Some Risk' },
];

function TogglePill({
  active,
  onClick,
  label,
  color,
}: { active: boolean; onClick: () => void; label: string; color: 'blue' | 'green' | 'yellow' | 'brand' }) {
  const palette = {
    blue: {
      text: 'var(--color-blue-solid)',
      bg: 'var(--color-blue-bg)',
      textHover: 'var(--color-blue-solid-hover)',
      bgHover: 'var(--color-blue-bg-hover)'
    },
    green: {
      text: 'var(--color-green-solid)',
      bg: 'var(--color-green-bg)',
      textHover: 'var(--color-green-solid-hover)',
      bgHover: 'var(--color-green-bg-hover)'
    },
    yellow: {
      text: 'var(--color-yellow-solid)',
      bg: 'var(--color-yellow-bg)',
      textHover: 'var(--color-yellow-solid-hover)',
      bgHover: 'var(--color-yellow-bg-hover)'
    },
    brand: {
      text: 'var(--color-brand-solid)',
      bg: 'var(--color-brand-bg)',
      textHover: 'var(--color-brand-solid-hover)',
      bgHover: 'var(--color-brand-bg-hover)'
    }
  }[color];

  return (
    <button
      className="px-2.5 py-1 pt-1.5 rounded-[2px] text-xs border"
      style={{
        color: active ? palette.text : 'var(--color-white)',
        backgroundColor: active ? palette.bg : 'transparent',
        borderColor: active ? palette.text : 'rgba(255,255,255,0.2)'
      }}
      onClick={onClick}
      onMouseEnter={(e) => {
        const el = e.currentTarget;
        if (active) {
          el.style.color = palette.textHover;
          el.style.backgroundColor = palette.bgHover;
        }
      }}
      onMouseLeave={(e) => {
        const el = e.currentTarget;
        if (active) {
          el.style.color = palette.text;
          el.style.backgroundColor = palette.bg;
        }
      }}
    >
      {label}
    </button>
  );
}

export default function LabelsFilters({ engagement, setEngagement, risk, setRisk, q, setQ, showSearch = true }: Props) {
  const toggle = (arr: string[], setArr: (v: string[]) => void, id: string) => {
    setArr(arr.includes(id) ? arr.filter((x) => x !== id) : [...arr, id]);
  };

  return (
    <div className="flex flex-col md:flex-row md:flex-wrap gap-4 items-start md:items-center">
      {/* Engagement */}
      <div className="flex items-center gap-2 order-2 md:order-1">
        {ENGAGEMENT_OPTIONS.map((opt) => (
          <TogglePill
            key={opt.id}
            active={engagement.includes(opt.id)}
            onClick={() => toggle(engagement, setEngagement, opt.id)}
            label={opt.label}
            color={
              opt.id === 'not_engaged' ? 'yellow' : opt.id === 'engaged' ? 'blue' : 'green'
            }
          />
        ))}
      </div>

      {/* Risk */}
      <div className="flex items-center gap-2 ml-0 md:ml-4 order-3 md:order-2">
        {RISK_OPTIONS.map((opt) => (
          <TogglePill
            key={opt.id}
            active={risk.includes(opt.id)}
            onClick={() => toggle(risk, setRisk, opt.id)}
            label={opt.label}
            color={opt.id === 'no_risk' ? 'green' : 'brand'}
          />
        ))}
      </div>

      {/* Search (optional, can be rendered by parent) */}
      {showSearch && (
        <div className="order-1 md:order-3 w-full md:w-auto md:ml-auto">
          <input
            value={q}
            onChange={(e) => setQ(e.target.value)}
            placeholder="Search user id"
            className="w-full md:w-64 px-3 py-1.5 rounded-full text-xs outline-none border"
            style={{ backgroundColor: 'var(--color-gray-dark)', color: 'white', borderColor: 'rgba(255,255,255,0.2)' }}
          />
        </div>
      )}
    </div>
  );
}
