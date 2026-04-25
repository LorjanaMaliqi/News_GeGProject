/** @type {import('tailwindcss').Config} */
module.exports = {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        brandy: "#6F1E1E",
        ink: "#000000",
        deep: "#5A5A5A",
        neutral: "#BDBDBD",
        surface: "#F2F2F2",
        white: "#FFFFFF",
        bg: "#E6E6E6"
      },
      fontFamily: {
        sans: ["Inter", "Montserrat", "ui-sans-serif", "system-ui", "sans-serif"]
      },
      boxShadow: {
        glass: "0 8px 24px rgba(0, 0, 0, 0.10)"
      }
    }
  },
  plugins: []
};
