import { useNavigate } from "react-router-dom";
import { Segmented } from "@/components/Segmented";
import { useKidsShelf } from "@/hooks/useKidsShelf";

export type ShelfSection = "collection" | "up-next" | "kids";

/** The parts of the Shelf tab, like the iPhone app. */
export function ShelfSections({ value }: { value: ShelfSection }) {
  const navigate = useNavigate();
  const kids = useKidsShelf();
  const options: { value: ShelfSection; label: string }[] = [
    { value: "collection", label: "Collection" },
    { value: "up-next", label: "Up Next" },
  ];
  if (kids?.enabled) options.push({ value: "kids", label: kids.name });

  return (
    <Segmented label="Section" value={value} options={options} onChange={(next) => navigate(`/${next}`)} />
  );
}
