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
     name: 'Tarifapp',
     short_name: 'Tarifapp',
     description: 'Calculadora de honorarios y oportunidades para estudiantes y egresados de carreras creativas.',
     theme_color: '#00628b',
     background_color: '#f5f5f7',
     display: 'standalone',
     orientation: 'portrait',
     lang: 'es-MX',
     scope: '/',
     start_url: '/',
     icons: [
      {
       src: '/icon-192.png',
       sizes: '192x192',
       type: 'image/png',
       purpose: 'any',
      },
      {
       src: '/icon-512.png',
       sizes: '512x512',
       type: 'image/png',
       purpose: 'any',
      },
      {
       src: '/icon-maskable-512.png',
       sizes: '512x512',
       type: 'image/png',
       purpose: 'maskable',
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