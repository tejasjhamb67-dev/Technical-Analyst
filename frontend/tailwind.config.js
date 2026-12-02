/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{ts,tsx}'],
  darkMode: 'class',
  theme: {
    extend: {
      colors: {
        brand: { 50: '#eff6ff', 100: '#dbeafe', 500: '#1d4ed8', 600: '#1e40af', 700: '#1e3a8a', 900: '#0b1f4d' },
      },
    },
  },
  plugins: [],
}
