import { type ComponentProps } from "react";
import { cn } from "../../lib/cn";

export type StatusBadgeVariant = "success" | "accent" | "neutral" | "warning" | "danger";

export interface StatusBadgeProps extends ComponentProps<"span"> {
  variant?: StatusBadgeVariant;
  dot?: boolean;
}

const VARIANT_CLASSES: Record<StatusBadgeVariant, string> = {
  success: "bg-[#3ECF8E]/10 text-[#3ECF8E] border-[#3ECF8E]/25",
  accent: "bg-[#4328EB]/15 text-indigo-300 border-indigo-500/35",
  neutral: "bg-zinc-500/15 text-zinc-300 border-zinc-500/25",
  warning: "bg-amber-500/10 text-amber-300 border-amber-500/25",
  danger: "bg-rose-500/10 text-rose-300 border-rose-500/25",
};

const DOT_CLASSES: Record<StatusBadgeVariant, string> = {
  success: "bg-[#3ECF8E] shadow-[0_0_8px_#3ECF8E]",
  accent: "bg-[#818cf8] shadow-[0_0_8px_#4328EB]",
  neutral: "bg-zinc-400",
  warning: "bg-amber-400 shadow-[0_0_6px_rgba(251,191,36,0.7)]",
  danger: "bg-rose-400 shadow-[0_0_6px_rgba(251,113,133,0.7)]",
};

/** Pill-shaped status badge following Emerald (#3ECF8E), Electric Indigo (#4328EB), and Zinc tints. */
export function StatusBadge({
  variant = "neutral",
  dot = false,
  className,
  children,
  ...props
}: StatusBadgeProps) {
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-xs font-medium tracking-tight whitespace-nowrap",
        VARIANT_CLASSES[variant],
        className
      )}
      {...props}
    >
      {dot && <span className={cn("h-1.5 w-1.5 rounded-full shrink-0", DOT_CLASSES[variant])} aria-hidden="true" />}
      {children}
    </span>
  );
}
