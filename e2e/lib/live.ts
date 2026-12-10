import { expect, type APIRequestContext } from '@playwright/test'
import { API, sql } from './api'

/** Connexion WebSocket d'un étudiant (jeton semé en base) ; garde tous les évènements reçus. */
export async function etudiant(idSession: number, jeton: string) {
  const ws = new WebSocket(`ws://localhost:8000/api/sessions/${idSession}/ws?jeton=${jeton}`)
  const events: { type: string; donnees: any }[] = []
  const attentes: (() => void)[] = []
  ws.addEventListener('message', (m) => { events.push(JSON.parse(String(m.data))); attentes.splice(0).forEach((f) => f()) })
  await new Promise<void>((ok, ko) => { ws.addEventListener('open', () => ok()); ws.addEventListener('error', () => ko(new Error('ws'))) })
  const attendre = async (type: string, ms = 5000) => {
    const t0 = Date.now()
    for (;;) {
      const e = events.find((x) => x.type === type)
      if (e) return e
      if (Date.now() - t0 > ms) throw new Error(`évènement ${type} non reçu ; reçus: ${events.map((x) => x.type).join(',')}`)
      await new Promise<void>((r) => { attentes.push(r); setTimeout(r, 100) })
    }
  }
  return {
    events, attendre, close: () => ws.close(),
    repondre: async (idQuestion: number, choix: string[]) => {
      const n = events.length
      ws.send(JSON.stringify({ type: 'reponse:envoyer', donnees: { idQuestion, choix } }))
      for (let i = 0; i < 50; i++) {
        const e = events.slice(n).find((x) => x.type === 'reponse:accuseReception' || x.type === 'reponse:refusee')
        if (e) return e.type
        await new Promise((r) => setTimeout(r, 100))
      }
      throw new Error('pas de réponse du serveur')
    },
  }
}

export const demarrerSeance = async (request: APIRequestContext, idSession: number) => {
  const r = await request.post(`${API}/sessions/${idSession}/demarrer`); expect(r.status(), await r.text()).toBe(200); return r.json()
}
export const cloreQuestion = (request: APIRequestContext, idSession: number, idQuestion: number) =>
  request.post(`${API}/sessions/${idSession}/questions/${idQuestion}/clore`)
export const questionSuivante = (request: APIRequestContext, idSession: number) => request.post(`${API}/sessions/${idSession}/question-suivante`)
/** Simule « la question est ouverte depuis `secondes` » sur l'horloge du serveur (même technique que les tests pytest). */
export const reculerChrono = (idSession: number, secondes: number) =>
  sql(`UPDATE quiz_sessions SET question_ouverte_le = strftime('%Y-%m-%dT%H:%M:%f+00:00', 'now', '-${secondes} seconds') WHERE id = ${idSession}`)
export const pointsDe = (participantId: number) => sql(`SELECT points FROM reponses WHERE participant_id = ${participantId}`).map((r) => r[0] as number)
export const demarrerQuestion = async (request: APIRequestContext, idSession: number, idQuestion: number) => {
  const r = await request.post(`${API}/sessions/${idSession}/questions/${idQuestion}/demarrer`); expect(r.status(), await r.text()).toBe(200); return r.json()
}

import { type Browser, type BrowserContext, type Page } from '@playwright/test'
/** Écran étudiant (navigateur séparé) : jeton déposé dans localStorage comme le fera l'écran « Rejoindre » ; renvoie page + contexte. */
export async function ecranEtudiant(browser: Browser, idSession: number, jeton: string, options: { decalageHorlogeMs?: number } = {}) {
  const ctx: BrowserContext = await browser.newContext({ viewport: { width: 390, height: 780 }, baseURL: 'http://localhost:5173' })
  await ctx.addInitScript(([id, j]) => localStorage.setItem('quizmo.participants', JSON.stringify({ [id as string]: j })), [String(idSession), jeton])
  const page: Page = await ctx.newPage()
  if (options.decalageHorlogeMs) await page.clock.install({ time: Date.now() + options.decalageHorlogeMs })
  await page.goto(`/seance/${idSession}/jouer`)
  return { page, ctx }
}

import { execFileSync } from 'node:child_process'
export type Spec = { pseudo: string; correct?: boolean; points?: number; contenu?: unknown; secondes?: number }
/** Ajoute des participants (et leurs réponses enregistrées) directement en base : aucune route « rejoindre » n'existe. */
export function lot(idSession: number, idQuestion: number, specs: Spec[]) {
  return JSON.parse(execFileSync('uv', ['run', 'python', 'e2e/seed.py', 'lot', process.env.QUIZMO_DB!, String(idSession), String(idQuestion), JSON.stringify(specs)],
    { cwd: new URL('../..', import.meta.url).pathname }).toString()) as { id: number; jeton: string; pseudo: string }[]
}
