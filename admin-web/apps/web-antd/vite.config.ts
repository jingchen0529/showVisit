import { defineConfig } from '@vben/vite-config';

export default defineConfig(async () => {
  return {
    application: {},
    vite: {
      server: {
        proxy: {
          '/api': {
            changeOrigin: true,
            target: process.env.VITE_API_PROXY_TARGET || 'http://127.0.0.1:8800',
            ws: true,
          },
        },
      },
    },
  };
});
