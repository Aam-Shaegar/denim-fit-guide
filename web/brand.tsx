import { useLayoutEffect, useRef, type CSSProperties } from "react";
import type { components } from "./api.js";

export type Theme = components["schemas"]["Theme"];
export type Logo = components["schemas"]["Logo"];

export function pixels(logo: Logo) {
  const values = Uint8ClampedArray.from(atob(logo.pixels), (c) =>
    c.charCodeAt(0),
  );
  return new ImageData(values, logo.width, logo.height);
}

export function BrandMark({ theme }: { theme: Theme }) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const { logo } = theme;
  useLayoutEffect(() => {
    if (logo)
      canvas.current?.getContext("2d")?.putImageData(pixels(logo), 0, 0);
  }, [logo]);
  return (
    <div className="brandmark">
      {logo && (
        <canvas
          ref={canvas}
          width={logo.width}
          height={logo.height}
          aria-hidden="true"
        />
      )}
      <span>{theme.name}</span>
    </div>
  );
}

export function foreground(hex: string) {
  const [r, g, b] = [1, 3, 5].map((i) => {
    const v = parseInt(hex.slice(i, i + 2), 16) / 255;
    return v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4;
  });
  const luminance = 0.2126 * r + 0.7152 * g + 0.0722 * b;
  return luminance > 0.179 ? "#000000" : "#ffffff";
}

export function themeStyle(theme?: Theme): CSSProperties | undefined {
  if (!theme) return;
  return {
    "--denim-accent": theme.accent,
    "--denim-ink": foreground(theme.accent),
    "--denim-radius": theme.rounded + "px",
  } as CSSProperties;
}
