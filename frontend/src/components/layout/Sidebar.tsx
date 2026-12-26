import { Link, useLocation } from "react-router-dom";
import { cn } from "@/lib/utils";
import { useKidsShelf } from "@/hooks/useKidsShelf";
import { NavIcon } from "@/components/NavIcon";
import { Logo } from "./Logo";
import {
  topNavItems,
  collectionNavItems,
  bottomNavItems,
  withKids,
} from "./nav-items";

export function Sidebar() {
  const location = useLocation();
  const kids = useKidsShelf();
  const searchParams = new URLSearchParams(location.search);
  const currentType = searchParams.get("type");

  return (
    <aside className="sidebar-wood hidden md:flex w-64 flex-col border-r border-sidebar-border">
      <div className="p-6">
        <Logo />
      </div>
      <nav className="flex-1 px-3 space-y-1">
        {withKids(topNavItems, kids?.enabled).map((item) => {
          const isActive =
            item.path === "/"
              ? location.pathname === "/"
              : location.pathname.startsWith(item.path);

          return (
            <Link
              key={item.path}
              to={item.path}
              className={cn(
                "flex items-center gap-3 rounded-lg px-3 py-2 text-sm transition-colors",
                isActive
                  ? "bg-sidebar-accent text-sidebar-accent-foreground border-l-2 border-brass"
                  : "text-sidebar-foreground/70 hover:bg-sidebar-accent hover:text-sidebar-accent-foreground"
              )}
            >
              <NavIcon name={item.icon} />
              {item.label}
            </Link>
          );
        })}

        {/* Collection section */}
        <div className="pt-4">
          <p className="px-3 pb-1 text-xs font-semibold uppercase tracking-wider text-brass-dark">
            Collection
          </p>
          {collectionNavItems.map((item) => {
            const path =
              item.type === "all"
                ? "/collection"
                : `/collection?type=${item.type}`;
            const isActive =
              item.type === "all"
                ? location.pathname.startsWith("/collection") && !currentType
                : location.pathname === "/collection" &&
                  currentType === item.type;

            return (
              <Link
                key={item.type}
                to={path}
                className={cn(
                  "flex items-center gap-3 rounded-lg px-3 py-2 text-sm transition-colors",
                  isActive
                    ? "bg-accent text-accent-foreground"
                    : "text-muted-foreground hover:bg-accent hover:text-accent-foreground"
                )}
              >
                <NavIcon name={item.icon} />
                {item.label}
              </Link>
            );
          })}
        </div>

        {/* Bottom items */}
        <div className="pt-4">
          {bottomNavItems.map((item) => {
            const isActive = location.pathname.startsWith(item.path);

            return (
              <Link
                key={item.path}
                to={item.path}
                className={cn(
                  "flex items-center gap-3 rounded-lg px-3 py-2 text-sm transition-colors",
                  isActive
                    ? "bg-accent text-accent-foreground"
                    : "text-muted-foreground hover:bg-accent hover:text-accent-foreground"
                )}
              >
                <NavIcon name={item.icon} />
                {item.label}
              </Link>
            );
          })}
        </div>
      </nav>
    </aside>
  );
}
