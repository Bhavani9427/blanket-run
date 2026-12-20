/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{js,ts,jsx,tsx}"],
  theme: {
    extend: {
      fontFamily: {
        sans: ['"Plus Jakarta Sans"', "Inter", "system-ui", "sans-serif"],
      },
      colors: {
        forest: {
          900: "#073B2A",
          800: "#0E4F39",
          700: "#176B45",
          600: "#1E8456",
          100: "#DCEFE8",
          50: "#EEF7F4",
        },
        cream: {
          canvas: "#F8F7F2",
          surface: "#F2EFE8",
          border: "#E6E2D8",
          borderStrong: "#D5CFC2",
          warm: "#F4E2CE",
          teal: "#DCEFE8",
        },
        ink: {
          900: "#172820",
          700: "#37473F",
          600: "#68766E",
          500: "#7F8D85",
        },
        // Legacy aliases preserved for existing sub-panels
        winter: {
          canvas: "#F8F7F2",
          surface: "#F2EFE8",
          border: "#E6E2D8",
          borderStrong: "#D5CFC2",
        },
        navy: {
          900: "#172820",
          800: "#1E352B",
          700: "#37473F",
          600: "#68766E",
          500: "#7F8D85",
        },
        relief: {
          50: "#FAF1E6",
          100: "#F4E2CE",
          500: "#176B45",
          600: "#073B2A",
          700: "#052C1F",
        },
      },
    },
  },
  plugins: [],
};
