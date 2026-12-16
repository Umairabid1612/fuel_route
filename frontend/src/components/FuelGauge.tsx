import { useRef } from "react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { clampGallons, MILES_PER_GALLON, TANK_GALLONS } from "@/lib/quantities";

const PRESETS = [
  { label: "Empty", gallons: 0 },
  { label: "25%", gallons: 12.5 },
  { label: "50%", gallons: 25 },
  { label: "75%", gallons: 37.5 },
  { label: "Full", gallons: TANK_GALLONS },
] as const;

export function FuelGauge({ gallons, onChange }: { gallons: number; onChange: (gallons: number) => void }) {
  const trackRef = useRef<HTMLDivElement>(null);
  const range = gallons * MILES_PER_GALLON;

  function setFromClientX(clientX: number) {
    const rect = trackRef.current?.getBoundingClientRect();
    if (!rect || rect.width <= 0) return;
    const ratio = Math.min(1, Math.max(0, (clientX - rect.left) / rect.width));
    onChange(clampGallons(ratio * TANK_GALLONS));
  }

  return (
    <fieldset className="space-y-3">
      <legend className="text-[11px] font-medium tracking-[0.14em] text-slate-600 uppercase dark:text-slate-300">
        Starting fuel
      </legend>
      <div className="flex items-end justify-between gap-3">
        <p className="text-slate-900 dark:text-slate-50">
          <span className="text-2xl font-semibold tabular-nums">
            {Number.isInteger(gallons) ? String(gallons) : gallons.toFixed(1)}
          </span>
          <span className="ml-1 text-sm text-slate-600 dark:text-slate-300">gal</span>
        </p>
        <p className="text-right text-sm text-slate-700 dark:text-slate-200">
          <span className="font-semibold tabular-nums">{Math.round((gallons / TANK_GALLONS) * 100)}%</span>
          <span className="text-slate-600 dark:text-slate-300">
            {" "}
            · {range.toLocaleString("en-US", { maximumFractionDigits: 1 })} mi
          </span>
        </p>
      </div>
      <div
        ref={trackRef}
        role="slider"
        tabIndex={0}
        aria-label="Starting fuel gauge"
        aria-valuemin={0}
        aria-valuemax={TANK_GALLONS}
        aria-valuenow={gallons}
        aria-valuetext={`${gallons} gallons, ${range} mile range`}
        className="cursor-pointer rounded-full py-2 focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-blue-700"
        onKeyDown={(event) => {
          const step = event.shiftKey ? 5 : 1;
          if (event.key === "ArrowRight" || event.key === "ArrowUp") {
            event.preventDefault();
            onChange(clampGallons(gallons + step));
          } else if (event.key === "ArrowLeft" || event.key === "ArrowDown") {
            event.preventDefault();
            onChange(clampGallons(gallons - step));
          } else if (event.key === "Home") {
            event.preventDefault();
            onChange(0);
          } else if (event.key === "End") {
            event.preventDefault();
            onChange(TANK_GALLONS);
          }
        }}
        onPointerDown={(event) => {
          event.currentTarget.setPointerCapture(event.pointerId);
          setFromClientX(event.clientX);
        }}
        onPointerMove={(event) => {
          if (event.currentTarget.hasPointerCapture(event.pointerId)) setFromClientX(event.clientX);
        }}
      >
        <div className="relative h-3 rounded-full bg-slate-200 dark:bg-slate-700">
          <div
            className="h-full rounded-full bg-teal-700 dark:bg-teal-400"
            style={{ width: `${(gallons / TANK_GALLONS) * 100}%` }}
          />
          <div
            className="absolute top-1/2 h-5 w-5 -translate-y-1/2 rounded-full border-2 border-white bg-teal-800 shadow dark:border-slate-900 dark:bg-teal-300"
            style={{ left: `calc(${(gallons / TANK_GALLONS) * 100}% - 10px)` }}
          />
        </div>
      </div>
      <div className="flex items-center gap-3">
        <label className="sr-only" htmlFor="starting-fuel">
          Starting fuel
        </label>
        <Input
          id="starting-fuel"
          type="number"
          inputMode="decimal"
          min={0}
          max={TANK_GALLONS}
          step={0.1}
          value={Number.isFinite(gallons) ? String(gallons) : ""}
          onChange={(event) => {
            if (event.target.value === "") {
              onChange(0);
              return;
            }
            const next = Number(event.target.value);
            if (Number.isFinite(next)) onChange(clampGallons(next));
          }}
          className="w-28 tabular-nums"
          aria-describedby="starting-fuel-unit"
        />
        <span id="starting-fuel-unit" className="text-sm text-slate-600 dark:text-slate-300">
          of {TANK_GALLONS} gal · {MILES_PER_GALLON} mpg
        </span>
      </div>
      <div role="group" aria-label="Fuel presets" className="grid grid-cols-5 gap-1.5">
        {PRESETS.map((preset) => (
          <Button
            key={preset.label}
            type="button"
            size="sm"
            variant={gallons === preset.gallons ? "default" : "outline"}
            aria-pressed={gallons === preset.gallons}
            onClick={() => onChange(preset.gallons)}
          >
            {preset.label}
          </Button>
        ))}
      </div>
    </fieldset>
  );
}
