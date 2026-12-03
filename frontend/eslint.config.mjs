import core from "eslint-config-next/core-web-vitals";
export default [
    ...core,
    { ignores: [".next/**", "out/**", "lib/schema.d.ts"] },
];
