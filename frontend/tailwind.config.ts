import type { Config } from "tailwindcss";

export default {
  content: ["./app/**/*.{ts,tsx}", "./components/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        brand: { 50: "#eef4ff", 100: "#dbe7fe", 500: "#3b6cf6", 600: "#2552e0", 700: "#1d41b5" },
      },
    },
  },
  plugins: [],
} satisfies Config;
