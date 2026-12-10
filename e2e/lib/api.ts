import { execFileSync } from 'node:child_process'
import { readFileSync } from 'node:fs'
import { expect, type APIRequestContext, type Page } from '@playwright/test'

export const API = 'http://localhost:8000/api'
const BACK = new URL('../..', import.meta.url).pathname
export const BRANCH = process.env.BRANCH ?? 'develop'

export const cap = (page: Page, nom: string) => page.screenshot({ path: `captures/${BRANCH}/${nom}.png`, fullPage: true })

export function pdf(pages: number): Buffer {
  const f = `fixtures/c${pages}p.pdf`
  execFileSync('uv', ['run', 'python', 'e2e/seed.py', 'pdf', String(pages), `e2e/${f}`], { cwd: BACK })
  return readFileSync(new URL(`../${f}`, import.meta.url))
}

export async function creerCours(request: APIRequestContext, titre: string, pages = 10, headers: Record<string, string> = {}) {
  const r = await request.post(`${API}/cours`, {
    headers,
    multipart: { titre, fichier: { name: 'c.pdf', mimeType: 'application/pdf', buffer: pdf(pages) } },
  })
  expect(r.status(), await r.text()).toBe(201)
  return (await r.json()).idCours as number
}

export const QCM = (enonce = 'Lire des données ?', multiple = false) => ({
  type: 'QCM', enonce, duree: 20,
  configuration: multiple
    ? { options: [{ id: 'a', libelle: 'INSERT', correcte: true }, { id: 'b', libelle: 'UPDATE', correcte: true }, { id: 'c', libelle: 'SELECT', correcte: false }], choixMultiple: true }
    : { options: [{ id: 'a', libelle: 'SELECT', correcte: true }, { id: 'b', libelle: 'DELETE', correcte: false }], choixMultiple: false },
})

export async function creerQuiz(request: APIRequestContext, idCours: number, titre: string, apresPage: number, questions: object[] = [QCM(), QCM('Écrire ?', true), QCM('Encore lire ?')], headers: Record<string, string> = {}) {
  const r = await request.post(`${API}/cours/${idCours}/quiz`, { headers, data: { titre, dureeDefaut: 20, apresPage, questions } })
  expect(r.status(), await r.text()).toBe(201)
  return (await r.json()) as { idQuiz: number; questions: { idQuestion: number }[] }
}

/** Séance lancée depuis la présentation (API), participants semés en base (pas de route « rejoindre »). */
export async function lancerSeance(request: APIRequestContext, idCours: number, positionQuiz: number, pseudos: string[] = ['Alice', 'Bob']) {
  const p = `${API}/cours/${idCours}/presentation`
  await request.get(p)
  await request.put(`${p}/position`, { data: { position: positionQuiz } })
  const l = await request.post(`${p}/quiz/lancer`)
  expect(l.status(), await l.text()).toBe(200)
  const body = await l.json()
  const idSession = body.session.idSession as number
  const participants: Record<string, { id: number; jeton: string }> = {}
  for (const pseudo of pseudos) {
    participants[pseudo] = JSON.parse(execFileSync('uv', ['run', 'python', 'e2e/seed.py', 'participant', process.env.QUIZMO_DB!, String(idSession), pseudo], { cwd: BACK }).toString())
  }
  return { idSession, code: body.session.code as string, participants, body }
}

const run = (...args: string[]) => execFileSync('uv', ['run', 'python', 'e2e/seed.py', ...args], { cwd: BACK, env: process.env }).toString().trim()
export const token = (sub: string, secondes = 3600) => run('token', sub, String(secondes))
export const sql = (requete: string) => JSON.parse(run('sql', process.env.QUIZMO_DB!, requete)) as unknown[][]
/** Cookie de session (le back lit `access_token`) : fait agir le navigateur comme cet enseignant. */
export const agirComme = (page: Page, sub: string, secondes = 3600) =>
  page.context().addCookies([{ name: 'access_token', value: token(sub, secondes), url: 'http://localhost:5173' }])
export const getQuiz = async (request: APIRequestContext, id: number) => request.get(`${API}/quiz/${id}`)

export const PNG_1X1 = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==', 'base64')
export const ajouterImage = (request: APIRequestContext, idQuestion: number, buffer: Buffer = PNG_1X1, name = 'i.png', mimeType = 'image/png') =>
  request.post(`${API}/questions/${idQuestion}/image`, { multipart: { image: { name, mimeType, buffer } } })
export const entetesB = () => ({ Authorization: `Bearer ${token('prof_b')}` })

/** À appeler en tête de spec : capture automatique `KO_<ID>.png` quand un test échoue. */
export function captureSurEchec(t: { afterEach: (fn: (a: { page: Page }, info: any) => Promise<void>) => void }) {
  t.afterEach(async ({ page }, info) => {
    if (info.status !== info.expectedStatus && info.status !== 'skipped') await cap(page, `KO_${info.title.split(' ')[0]}`).catch(() => {})
  })
}

import { readdirSync } from 'node:fs'
/** Fichiers présents dans le dossier des images du serveur (`{storage}/medias`). */
export const fichiersImages = () => { try { return readdirSync(`${process.env.QUIZMO_STORAGE}/medias`).sort() } catch { return [] as string[] } }
export const fixture = (nom: string) => new URL(`../fixtures/${nom}`, import.meta.url).pathname

import { writeFileSync } from 'node:fs'
/** Écrit un fichier de test dans fixtures/ et renvoie son chemin. */
export function fichierTest(nom: string, contenu: Buffer | string) { const p = new URL(`../fixtures/${nom}`, import.meta.url).pathname; writeFileSync(p, contenu); return p }
export function pdfFichier(pages: number) { pdf(pages); return new URL(`../fixtures/c${pages}p.pdf`, import.meta.url).pathname }
