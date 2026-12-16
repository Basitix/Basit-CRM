import { type ComponentProps, type PointerEvent } from "react";
import { cn } from "../../lib/cn";

export interface GlassCardProps extends ComponentProps<"div"> {
  /** Enable interactive white radial spotlight tracking the cursor on hover. */
  spotlight?: boolean;
}

/**
 * macOS/Vercel-inspired translucent zinc glass panel with a 1px inner border,
 * soft top-edge highlight, and optional hardware-composited hover spotlight.
 */
export function GlassCard({
  spotlight = true,
  className,
  onPointerMove,
  children,
  ...props
}: GlassCardProps) {
  const handlePointerMove = (e: PointerEvent<HTMLDivElement>) => {
    if (spotlight) {
      const rect = e.currentTarget.getBoundingClientRect();
      e.currentTarget.style.setProperty("--mx", `${e.clientX - rect.left}px`);
      e.currentTarget.style.setProperty("--my", `${e.clientY - rect.top}px`);
    }
    onPointerMove?.(e);
  };

  return (
    <div
      onPointerMove={handlePointerMove}
      className={cn(
        "relative rounded-xl border border-white/10 bg-zinc-900/50 p-5 backdrop-blur-md",
        "shadow-[0_12px_32px_rgba(0,0,0,0.4),inset_0_1px_0_rgba(255,255,255,0.08)]",
        "transition-colors duration-150",
        spotlight && "glass-spotlight",
        className
      )}
      {...props}
    >
      {children}
    </div>
  );
}
