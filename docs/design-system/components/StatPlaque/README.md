# StatPlaque
A small brushed-brass nameplate showing one collection count on the dashboard; each opens that part of the collection.

Hand-written from the stat grid in `frontend/src/pages/DashboardPage.tsx` and `.stat-plaque` in `index.css` (a page pattern, not an exported component).

- Fill: 145° gradient over `plaque-1` … `plaque-5`, 1px `plaque-border`, `shadow-plaque`, `radius-lg`, padding `space-1.5` × `space-3`.
- One line, left to right: 16px stroke icon (`primary-foreground` at 60%), label in `overline` (`primary-foreground` at 70%), count in Geist 14px bold with tabular figures, `primary-foreground` (≈5.8:1 on the plaque).
- Strip, not grid: a single row with gap `space-2`. Below `sm` it scrolls sideways (bleeding to the page edge, scrollbar hidden); from `sm` it wraps. Show pill Skeletons while loading.
- Order and icons come from the sidebar's Collection nav (`collectionNavItems`): "All" carries the total; types with a count of 0 are left off.
- **Consumer provides:** label, icon, count, link. One plaque per media type; don't use plaques for anything that isn't a count.
