// @ts-check
import { defineConfig } from 'astro/config';
import { VitePWA } from 'vite-plugin-pwa';

export default defineConfig({
 integrations: [],
 vite: {
  plugins: [
   VitePWA({
    registerType: 'autoUpdate',
    manifest: {
     name: 'TARIFA',
     short_name: 'TARIFA',
     description: 'Calculadora de honorarios para estudiantes de Diseño Gráfico del ',
     theme_color: '#000000',
     background_color: '#f5f5f7',
     display: 'standalone',
     orientation: 'portrait',
     scope: '/',
     start_url: '/',
     icons: [
      {
       src: '/favicon-32.png',
       sizes: '32x32',
       type: 'image/png',
      },
      {
       src: '/apple-touch-icon.png',
       sizes: '180x180',
       type: 'image/png',
      },
     ],
    },
    workbox: {
     globPatterns: ['**/*.{js,css,html,ico,png,svg,webp,woff2}'],
     cleanupOutdatedCaches: true,
    },
   }),
  ],
 },
});