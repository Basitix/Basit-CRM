import { type ComponentProps } from "react";
import { cn } from "../../lib/cn";

export type AnimatedButtonVariant = "primary" | "secondary" | "danger";

export interface AnimatedButtonProps extends ComponentProps<"button"> {
  variant?: AnimatedButtonVariant;
  isLoading?: boolean;
}

const VARIANT_CLASSES: Record<AnimatedButtonVariant, string> = {
  primary:
    "bg-[#4328EB] text-white border-indigo-400/35 shadow-[0_1px_2px_rgba(0,0,0,0.45),inset_0_1px_0_rgba(255,255,255,0.18)] hover:bg-[#3a20d8] hover:border-indigo-400/60 hover:shadow-[0_8px_24px_-4px_rgba(67,40,235,0.55),inset_0_1px_0_rgba(255,255,255,0.22)]",
  secondary:
    "bg-white/5 text-zinc-100 border-white/10 backdrop-blur-md shadow-[0_1px_2px_rgba(0,0,0,0.35),inset_0_1px_0_rgba(255,255,255,0.06)] hover:bg-white/10 hover:border-white/20 hover:text-white hover:shadow-[0_6px_18px_-4px_rgba(0,0,0,0.45)]",
  danger:
    "bg-rose-500/10 text-rose-300 border-rose-500/25 shadow-[0_1px_2px_rgba(0,0,0,0.35)] hover:bg-rose-500/20 hover:text-rose-200 hover:border-rose-500/45 hover:shadow-[0_6px_20px_-4px_rgba(244,63,94,0.35)]",
};

/**
 * Hardware-accelerated button with hover lift, active scale compression,
 * Electric Indigo focus ring, and inline rotating SVG spinner state.
 */
export function AnimatedButton({
  variant = "primary",
  isLoading = false,
  disabled,
  type = "button",
  className,
  children,
  ...props
}: AnimatedButtonProps) {
  return (
    <button
      type={type}
      disabled={disabled || isLoading}
      aria-busy={isLoading || undefined}
      className={cn(
        "inline-flex items-center justify-center gap-2 rounded-lg border px-3.5 py-2 text-sm font-medium tracking-tight",
        "transform-gpu transition-all duration-150 ease-out cursor-pointer select-none",
        "hover:-translate-y-0.5 active:scale-95",
        "focus:outline-none focus-visible:ring-2 focus-visible:ring-indigo-500/50 focus-visible:ring-offset-2 focus-visible:ring-offset-zinc-950",
        "disabled:pointer-events-none disabled:opacity-55 disabled:transform-none",
        VARIANT_CLASSES[variant],
        className
      )}
      {...props}
    >
      {isLoading && (
        <svg
          className="h-4 w-4 shrink-0 animate-spin"
          viewBox="0 0 24 24"
          fill="none"
          aria-hidden="true"
        >
          <circle
            className="opacity-25"
            cx="12"
            cy="12"
            r="9"
            stroke="currentColor"
            strokeWidth="2.5"
          />
          <path
            className="opacity-90"
            fill="currentColor"
            d="M12 3a9 9 0 0 1 9 9h-2.5A6.5 6.5 0 0 0 12 5.5V3Z"
          />
        </svg>
      )}
      {children}
    </button>
  );
}
