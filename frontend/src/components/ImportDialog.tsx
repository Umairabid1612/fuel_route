import { useState } from "react";
import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
export function ImportDialog({ onImport }: { onImport: (text: string) => string | null }) {
  const [open, setOpen] = useState(false);
  const [text, setText] = useState("");
  const [error, setError] = useState<string | null>(null);

  function apply(raw: string) {
    const message = onImport(raw);
    setError(message);
    if (!message) {
      setOpen(false);
      setText("");
    }
  }

  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        setOpen(next);
        if (!next) setError(null);
      }}
      trigger={
        <Button type="button" variant="outline" size="sm">
          Import JSON
        </Button>
      }
      title="Import an optimize response"
      description="Paste the JSON returned by Postman. The map is drawn locally and the route is not requested again."
    >
      <textarea
        value={text}
        onChange={(event) => setText(event.target.value)}
        aria-label="Optimize response JSON"
        className="h-40 w-full rounded-md border border-slate-300 bg-white p-2 font-mono text-xs text-slate-900 dark:border-slate-600 dark:bg-slate-950 dark:text-slate-100"
        placeholder='{"feasible": true, "route": { "geometry": { "type": "LineString", ... } } }'
      />
      <div className="mt-3 flex flex-wrap items-center gap-2">
        <Button type="button" onClick={() => apply(text)} disabled={!text.trim()}>
          Show on map
        </Button>
        <label className="text-xs text-slate-600 dark:text-slate-300">
          <input
            type="file"
            accept="application/json,.json"
            className="sr-only"
            onChange={(event) => {
              const file = event.target.files?.[0];
              if (!file) return;
              void file.text().then((contents) => {
                setText(contents);
                apply(contents);
              });
            }}
          />
          <span className="inline-flex h-9 cursor-pointer items-center rounded-md border border-slate-300 px-3 dark:border-slate-600">
            Choose file
          </span>
        </label>
      </div>
      {error && (
        <p role="alert" className="mt-2 text-sm text-red-700 dark:text-red-300">
          {error}
        </p>
      )}
      <p className="mt-3 text-xs text-slate-600 dark:text-slate-300">
        A map link from the API is preferred. Shared links expire after 30 minutes and do not recompute routing. The file must include route.geometry.
      </p>
    </Dialog>
  );
}
