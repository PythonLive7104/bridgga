import { ImageResponse } from "next/og";

import { SITE_NAME } from "@/lib/site";

export const alt = "Bridgga: turn your website into a customer acquisition engine";
export const size = { width: 1200, height: 630 };
export const contentType = "image/png";

/**
 * The picture shown when a link is shared. Drawn in code, so it needs no asset
 * to keep in step with the brand and cannot go stale.
 */
export default function OpengraphImage() {
  return new ImageResponse(
    <div
      style={{
        width: "100%",
        height: "100%",
        display: "flex",
        flexDirection: "column",
        justifyContent: "center",
        padding: "80px",
        background: "linear-gradient(135deg, #0f1226 0%, #232a5c 100%)",
        color: "white",
      }}
    >
      <div style={{ fontSize: 36, letterSpacing: 6, color: "#9aa4ff", fontWeight: 700 }}>
        {SITE_NAME.toUpperCase()}
      </div>
      <div style={{ fontSize: 76, fontWeight: 700, lineHeight: 1.1, marginTop: 28 }}>
        Turn your website into a customer acquisition engine
      </div>
      <div style={{ fontSize: 32, marginTop: 36, color: "#c7ccff" }}>
        Find who needs what you sell. Reach them. Track it to revenue.
      </div>
    </div>,
    size,
  );
}
