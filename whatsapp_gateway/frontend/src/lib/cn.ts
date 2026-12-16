import { clsx, type ClassValue } from "clsx";
import { twMerge } from "tailwind-merge";

/** Merge Tailwind CSS class names safely with conditional clsx support. */
export function cn(...inputs: ClassValue[]): string {
  return twMerge(clsx(inputs));
}
