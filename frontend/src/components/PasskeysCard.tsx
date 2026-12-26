import { useEffect, useState } from "react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { addPasskey, listPasskeys, passkeysAvailable, removePasskey, wasCancelled, type Passkey } from "@/lib/passkeys";

const day = (iso: string) => new Date(iso).toLocaleDateString();

/** Passkeys in Settings. Hidden where they can't work. */
export function PasskeysCard() {
  const [passkeys, setPasskeys] = useState<Passkey[] | null>(null);
  const [name, setName] = useState("");
  const [password, setPassword] = useState("");
  const [isBusy, setIsBusy] = useState(false);

  useEffect(() => {
    passkeysAvailable()
      .then((yes) => (yes ? listPasskeys() : null))
      .then(setPasskeys)
      .catch(() => setPasskeys(null));
  }, []);

  if (!passkeys) return null;

  const run = async (work: () => Promise<void>) => {
    setIsBusy(true);
    try {
      await work();
    } catch (err) {
      if (!wasCancelled(err)) toast.error(err instanceof Error ? err.message : "Something went wrong");
    } finally {
      setIsBusy(false);
    }
  };

  const add = () =>
    run(async () => {
      const passkey = await addPasskey(password, name.trim() || "Passkey");
      setPasskeys([...passkeys, passkey]);
      setName("");
      setPassword("");
      toast.success("Passkey added");
    });

  const remove = (passkey: Passkey) =>
    run(async () => {
      await removePasskey(passkey.id);
      setPasskeys(passkeys.filter((p) => p.id !== passkey.id));
      toast.success("Passkey removed. You can delete it from your password manager too.");
    });

  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-base">Passkeys</CardTitle>
      </CardHeader>
      <CardContent className="space-y-4">
        <p className="text-sm text-muted-foreground">
          Sign in with Face ID, Touch ID or your password manager. Your password keeps working too.
        </p>
        {passkeys.length > 0 && (
          <ul className="space-y-2">
            {passkeys.map((p) => (
              <li key={p.id} className="flex items-center justify-between gap-4 rounded-md border p-3">
                <div className="min-w-0">
                  <p className="truncate text-sm font-medium">{p.name}</p>
                  <p className="text-xs text-muted-foreground">
                    Added {day(p.created_at)} · {p.last_used_at ? `Last used ${day(p.last_used_at)}` : "Not used yet"}
                  </p>
                </div>
                <Button variant="outline" size="sm" disabled={isBusy} onClick={() => remove(p)} aria-label={`Remove ${p.name}`}>
                  Remove
                </Button>
              </li>
            ))}
          </ul>
        )}
        <form
          className="space-y-4"
          onSubmit={(e) => {
            e.preventDefault();
            add();
          }}
        >
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <div className="space-y-2">
              <Label htmlFor="passkey-name">Name</Label>
              <Input id="passkey-name" value={name} maxLength={100} placeholder="iPhone" onChange={(e) => setName(e.target.value)} />
            </div>
            <div className="space-y-2">
              <Label htmlFor="passkey-password">Current Password</Label>
              <Input
                id="passkey-password"
                type="password"
                autoComplete="current-password"
                value={password}
                required
                onChange={(e) => setPassword(e.target.value)}
              />
            </div>
          </div>
          <Button type="submit" disabled={isBusy}>
            Add a passkey
          </Button>
        </form>
      </CardContent>
    </Card>
  );
}
