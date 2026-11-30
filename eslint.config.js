import js from "@eslint/js";
import globals from "globals";

// Covers the ingestion package (Node.js) and the dashboard scripts (browser).
// packages/reddit-devvit is TypeScript and is checked by its own "typecheck".
export default [
  { ignores: ["**/node_modules/", ".venv/", "packages/reddit-devvit/"] },
  js.configs.recommended,
  {
    rules: {
      complexity: ["warn", 10],
      eqeqeq: "error",
      "no-shadow": "warn",
      "no-var": "error",
      "prefer-const": "error",
    },
  },
  {
    files: ["packages/ingestion/**/*.js"],
    languageOptions: { globals: globals.node },
  },
  {
    files: ["static/**/*.js"],
    languageOptions: {
      sourceType: "script",
      globals: { ...globals.browser, Chart: "readonly", L: "readonly" },
    },
  },
];
