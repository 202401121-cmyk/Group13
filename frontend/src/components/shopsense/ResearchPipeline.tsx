import { ClipboardList, Search, ShieldCheck, Scale, Check } from "lucide-react";

const stages = [
  { label: "Intake", icon: ClipboardList },
  { label: "Research", icon: Search },
  { label: "Verify", icon: ShieldCheck },
  { label: "Match", icon: Scale },
  { label: "Decide", icon: Check },
];

export function ResearchPipeline() {
  return (
    <div
      className="research-pipeline mt-16 border-t border-border pt-10"
      data-reveal
      data-motion-loop
    >
      <p className="eyebrow text-center">Workflow illustration · Not live research</p>
      <ol
        aria-label="ShopSense workflow illustration"
        className="mx-auto mt-6 grid max-w-3xl grid-cols-5"
      >
        {stages.map(({ label, icon: Icon }) => (
          <li
            key={label}
            className="pipeline-stage relative flex min-w-0 flex-col items-center gap-3"
          >
            <span className="pipeline-connector" aria-hidden />
            <span className="pipeline-icon relative grid h-10 w-10 place-items-center rounded-lg border border-border bg-card text-foreground sm:h-12 sm:w-12">
              <Icon className="h-4 w-4" aria-hidden />
              <span
                className="pipeline-indicator absolute -right-0.5 -top-0.5 h-1.5 w-1.5 rounded-full bg-glow"
                aria-hidden
              />
            </span>
            <span className="text-[11px] font-medium text-foreground sm:text-sm">{label}</span>
          </li>
        ))}
      </ol>
    </div>
  );
}
