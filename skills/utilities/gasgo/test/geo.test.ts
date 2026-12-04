import { expect, test } from "bun:test";
import { haversineKm } from "../src/geo.ts";

test("haversine: zero distance", () => {
  expect(haversineKm({ lat: 4.65, lng: -74.08 }, { lat: 4.65, lng: -74.08 })).toBeCloseTo(0, 5);
});

test("haversine: Bogotá DANE centroid → El Dorado airport ≈ 7 km", () => {
  const centroid = { lat: 4.64925, lng: -74.107 };
  const eldorado = { lat: 4.7016, lng: -74.1469 };
  const d = haversineKm(centroid, eldorado);
  expect(d).toBeGreaterThan(5);
  expect(d).toBeLessThan(9);
});

test("haversine: symmetric", () => {
  const a = { lat: 6.2442, lng: -75.5812 };
  const b = { lat: 3.4516, lng: -76.532 };
  expect(haversineKm(a, b)).toBeCloseTo(haversineKm(b, a), 6);
});
