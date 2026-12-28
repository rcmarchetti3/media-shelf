import { useId } from "react";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";

/** When and where a movie was seen in theaters. `day` is YYYY-MM-DD, or "" when unknown. */
export function TheaterFields({
  day,
  theater,
  onChange,
}: {
  day: string;
  theater: string;
  onChange: (next: { day: string; theater: string }) => void;
}) {
  const id = useId();
  return (
    <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
      <div className="space-y-2">
        <Label htmlFor={`${id}-day`}>Date seen</Label>
        <Input
          id={`${id}-day`}
          type="date"
          value={day}
          onChange={(e) => onChange({ day: e.target.value, theater })}
        />
      </div>
      <div className="space-y-2">
        <Label htmlFor={`${id}-theater`}>Theater</Label>
        <Input
          id={`${id}-theater`}
          placeholder="e.g. AMC Lincoln Square"
          maxLength={200}
          value={theater}
          onChange={(e) => onChange({ day, theater: e.target.value })}
        />
      </div>
    </div>
  );
}
