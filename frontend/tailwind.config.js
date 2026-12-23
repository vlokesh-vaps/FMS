/** @type {import('tailwindcss').Config} */
export default {
  darkMode: "class",
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        brand: {
          primary: "#0463c2",
          header: "#3a5999",
          navy: "#0d4073",
          active: "#205081",
          canvas: "#ecf0f5",
          border: "#d9dce1",
          accent: "#ff9800",
        },
      },
    },
  },
  plugins: [],
};
