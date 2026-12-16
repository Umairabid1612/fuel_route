export type PriceBand = "low" | "mid" | "high";

export function priceBand(price: number, sortedPrices: number[]): PriceBand {
  if (sortedPrices.length === 0 || !Number.isFinite(price)) return "mid";
  const lowCut = sortedPrices[Math.floor((sortedPrices.length - 1) * 0.33)] ?? price;
  const midCut = sortedPrices[Math.floor((sortedPrices.length - 1) * 0.66)] ?? price;
  if (price <= lowCut) return "low";
  if (price <= midCut) return "mid";
  return "high";
}

export function sortPrices(prices: number[]): number[] {
  return prices.filter((price) => Number.isFinite(price)).sort((a, b) => a - b);
}
