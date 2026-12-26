import { useState } from "react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { shareKidsShelf, useKidsShelf } from "@/hooks/useKidsShelf";
import { renameKidsShelf } from "@/lib/kids";

/** What to call the Kids section. Shown only when the server has one. */
export function KidsNameCard() {
  const shelf = useKidsShelf();
  const [draft, setDraft] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  if (!shelf?.enabled) return null;
  const name = draft ?? shelf.name;

  const save = async () => {
    setSaving(true);
    try {
      shareKidsShelf(await renameKidsShelf(name));
      setDraft(null);
      toast.success("Name saved");
    } catch {
      toast.error("Couldn't save the name");
    } finally {
      setSaving(false);
    }
  };

  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-base">Kids section</CardTitle>
      </CardHeader>
      <CardContent className="space-y-4">
        <div className="max-w-sm space-y-2">
          <Label htmlFor="kids-name">Name of your kid or kids</Label>
          <Input
            id="kids-name"
            value={name}
            maxLength={30}
            placeholder="Kids"
            onChange={(e) => setDraft(e.target.value)}
          />
        </div>
        <Button onClick={save} disabled={saving || name.trim() === shelf.name}>
          {saving ? "Saving..." : "Save name"}
        </Button>
      </CardContent>
    </Card>
  );
}
