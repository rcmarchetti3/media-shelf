import { cn } from "@/lib/utils";
import { icons } from "@/components/layout/nav-items";

/** One of the app's own stroke icons, drawn to match the symbol the iPhone app uses. */
export function NavIcon({ name, filled, className }: { name: string; filled?: boolean; className?: string }) {
  return (
    <svg
      className={cn("h-5 w-5 shrink-0", className)}
      fill={filled ? "currentColor" : "none"}
      viewBox="0 0 24 24"
      stroke="currentColor"
      strokeWidth={1.5}
      aria-hidden="true"
    >
      <path strokeLinecap="round" strokeLinejoin="round" d={icons[name]} />
    </svg>
  );
}
