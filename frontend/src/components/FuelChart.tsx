import { CartesianGrid, Line, LineChart, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import type { TripResponse } from "@/api/types";
import { fuelProfile } from "@/lib/fuelProfile";
import { parseQuantity } from "@/lib/quantities";

export function FuelChart({ trip }: { trip: TripResponse }) {
  const points = fuelProfile(trip);
  if (points.length < 2) return null;
  const capacity = Number(trip.assumptions?.tank_capacity_gallons ?? "50");
  const reserve = parseQuantity(trip.fuel_plan?.reserve_gallons);
  return (
    <section aria-label="Fuel on board along the trip" className="space-y-2">
      <h3 className="text-[11px] font-medium tracking-[0.14em] text-slate-600 uppercase dark:text-slate-300">Fuel profile</h3>
      <p className="text-xs text-slate-600 dark:text-slate-300">
        Drawn from the returned plan: fuel falls while driving and rises at a purchase. This is not a second optimizer.
      </p>
      <div className="h-52 w-full">
        <ResponsiveContainer width="100%" height="100%">
          <LineChart data={points} margin={{ top: 16, right: 12, left: 0, bottom: 16 }}>
            <CartesianGrid strokeDasharray="3 3" stroke="currentColor" className="text-slate-200 dark:text-slate-700" />
            <XAxis
              dataKey="mile"
              type="number"
              domain={["dataMin", "dataMax"]}
              tick={{ fontSize: 11 }}
              stroke="currentColor"
              className="text-slate-600 dark:text-slate-300"
              tickFormatter={(value: number) => `${Math.round(value)}`}
              label={{ value: "Driving miles", position: "insideBottom", offset: -2, fontSize: 11 }}
            />
            <YAxis
              tick={{ fontSize: 11 }}
              width={36}
              stroke="currentColor"
              className="text-slate-600 dark:text-slate-300"
              domain={[0, Math.max(capacity, ...points.map((point) => point.gallons)) + 6]}
            />
            <Tooltip
              formatter={(value) => [`${Number(value).toFixed(2)} gal`, "Fuel"]}
              labelFormatter={(_label, payload) => {
                const point = payload?.[0]?.payload as { label?: string; mile?: number } | undefined;
                return point ? `${point.label} · ${point.mile?.toFixed(1)} mi` : "";
              }}
            />
            {Number.isFinite(capacity) && (
              <ReferenceLine
                y={capacity}
                stroke="#64748b"
                strokeDasharray="4 4"
                label={{ value: "Tank", position: "insideTopRight", fontSize: 10, fill: "#64748b" }}
              />
            )}
            {Number.isFinite(reserve) && reserve > 0 && (
              <ReferenceLine y={reserve} stroke="#b45309" strokeDasharray="2 3" />
            )}
            <Line
              type="linear"
              dataKey="gallons"
              stroke="#0f766e"
              strokeWidth={2}
              dot={{ r: 3, fill: "#0f766e" }}
              isAnimationActive={false}
            />
          </LineChart>
        </ResponsiveContainer>
      </div>
      <table className="sr-only">
        <caption>Fuel on board at each point in the returned plan</caption>
        <thead>
          <tr>
            <th>Point</th>
            <th>Miles</th>
            <th>Gallons</th>
          </tr>
        </thead>
        <tbody>
          {points.map((point) => (
            <tr key={`${point.label}-${point.mile}`}>
              <td>{point.label}</td>
              <td>{point.mile}</td>
              <td>{point.gallons}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}
