import next from "eslint-config-next/core-web-vitals";
import typescript from "eslint-config-next/typescript";

const config = [
  ...next,
  ...typescript,
  // The links load whole pages (src/dashboard/Header.tsx).
  {
    rules: {
      "@next/next/no-html-link-for-pages": "off",
      "@next/next/no-location-assign-relative-destination": "off",
    },
  },
  { ignores: [".next/", "out/", "next-env.d.ts"] },
];

export default config;
