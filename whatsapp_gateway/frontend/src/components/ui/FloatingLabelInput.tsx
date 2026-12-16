import { type ComponentProps, useId } from "react";
import { cn } from "../../lib/cn";

export interface FloatingLabelInputProps extends ComponentProps<"input"> {
  label?: string;
  containerClassName?: string;
  error?: string;
}

/**
 * Sleek dark-mode text input whose floating label smoothly scales and translates
 * to the top edge on focus or non-empty value, with an Electric Indigo focus ring.
 */
export function FloatingLabelInput({
  id,
  label,
  placeholder,
  error,
  containerClassName,
  className,
  ...props
}: FloatingLabelInputProps) {
  const generatedId = useId();
  const inputId = id || generatedId;
  const displayLabel = label ?? placeholder ?? "";

  return (
    <div className={cn("relative w-full", containerClassName)}>
      <input
        id={inputId}
        placeholder=" "
        aria-invalid={Boolean(error) || undefined}
        className={cn(
          "peer w-full rounded-lg border bg-zinc-900/70 px-3.5 pt-5 pb-1.5 text-sm text-zinc-100",
          "border-white/10 transition-all duration-150 ease-out",
          "hover:border-white/20 hover:bg-zinc-900/90",
          "focus:border-[#4328EB] focus:bg-zinc-900 focus:outline-none focus:ring-2 focus:ring-indigo-500/50",
          "disabled:cursor-not-allowed disabled:opacity-55",
          error && "border-rose-500/60 focus:border-rose-400 focus:ring-rose-500/40",
          className
        )}
        {...props}
      />
      {displayLabel && (
        <label
          htmlFor={inputId}
          className={cn(
            "pointer-events-none absolute start-3.5 top-2 translate-y-0 origin-top-left rtl:origin-top-right",
            "max-w-[calc(100%-1.75rem)] truncate text-xs font-medium text-zinc-400",
            "transition-all duration-150 ease-out",
            "peer-placeholder-shown:top-1/2 peer-placeholder-shown:-translate-y-1/2 peer-placeholder-shown:text-sm",
            "peer-focus:top-2 peer-focus:translate-y-0 peer-focus:text-xs peer-focus:text-indigo-400",
            error && "peer-focus:text-rose-400"
          )}
        >
          {displayLabel}
        </label>
      )}
      {error && <p className="mt-1 text-xs text-rose-400">{error}</p>}
    </div>
  );
}
