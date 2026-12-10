import { defineConfig } from '@playwright/test'

// Back : http://localhost:8000 (QUIZMO_UTILISATEUR_DEV=enseignantA), front : http://localhost:5173 (VITE_API_MODE=http).
export default defineConfig({
  testDir: './tests',
  workers: 1,
  timeout: 60_000,
  reporter: [['list']],
  use: { baseURL: 'http://localhost:5173', screenshot: 'only-on-failure' },
})
