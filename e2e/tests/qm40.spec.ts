import { test, expect, type APIRequestContext, type Browser } from '@playwright/test'
import { API, cap, captureSurEchec, creerCours, creerQuiz, sql, token, lancerSeance } from '../lib/api'
import { demarrerSeance, lot, ecranEtudiant } from '../lib/live'

captureSurEchec(test)
// Cahier QM-40 : 12 participants P0..P11 ; scores 1200,1100,1000,1000(égalité),800,...  ; l'étudiant « moi » = P0 (1er), P2 (ex aequo) ou P11 (12e, hors top 10).
const uid = () => Math.random().toString(36).slice(2, 6)
const SCORES = [1200, 1100, 1000, 1000, 800, 700, 600, 500, 400, 300, 200, 100]
async function seance(request: APIRequestContext, ouvrirEtClore: 'aucune' | 'q1' | 'fin') {
  const c = await creerCours(request, `C-${uid()}`, 5)
  const q = await creerQuiz(request, c, 'Q1', 2)
  const s = await lancerSeance(request, c, 3, [])
  const ps = lot(s.idSession, q.questions[0].idQuestion, SCORES.map((points, i) => ({ pseudo: `P${i}`, correct: true, points, contenu: ['a'] })))
  await demarrerSeance(request, s.idSession)
  const suivante = () => request.post(`${API}/sessions/${s.idSession}/question-suivante`)
  await suivante() // ouvre Q1
  if (ouvrirEtClore !== 'aucune') await suivante() // clôt Q1, ouvre Q2
  if (ouvrirEtClore === 'fin') { await suivante(); await suivante() }
  return { ...s, ps, suivante }
}
const ouvrir = async (browser: Browser, id: number, jeton: string) => {
  const { page } = await ecranEtudiant(browser, id, jeton)
  await page.goto(`/seance/${id}/classement`)
  return page
}

test('RC-01 Consulter : top 10 + ma ligne', async ({ request, browser }) => {
  const s = await seance(request, 'q1')
  const page = await ouvrir(browser, s.idSession, s.ps[0].jeton)
  await expect(page.getByRole('heading', { name: 'Classement' })).toBeVisible()
  await expect(page.getByLabel('Votre position')).toContainText('P0')
  const txt = await page.locator('main').innerText()
  console.log('RC-01', txt.replace(/\n+/g, ' | ').slice(0, 300))
  for (let i = 0; i < 10; i++) await expect(page.getByText(`P${i}`, { exact: true }).first()).toBeVisible()
  await expect(page.getByText('1 200 pts').first()).toBeVisible()
  await cap(page, 'RC-01_classement')
})

test('RC-02 Aucune question close', async ({ request, browser }) => {
  const s = await seance(request, 'aucune')
  const page = await ouvrir(browser, s.idSession, s.ps[0].jeton)
  await expect(page.getByText('Le classement s’affichera après la première question.')).toBeVisible()
  await cap(page, 'RC-02_attente')
})

test('RC-03 Hors du top 10', async ({ request, browser }) => {
  const s = await seance(request, 'q1')
  const page = await ouvrir(browser, s.idSession, s.ps[11].jeton)
  await expect(page.getByLabel('Votre position').first()).toContainText('P11')
  const lignes = await page.locator('section[aria-labelledby="ranking-title"] li').allInnerTexts()
  console.log('RC-03 lignes:', lignes.length, '| dernière:', lignes.at(-1)?.replace(/\n+/g, ' '))
  expect(lignes.at(-1)).toContain('P11')
  expect(lignes.some((l) => l.includes('P9'))).toBe(true) // 10e ligne
  expect(lignes.some((l) => l.includes('P10'))).toBe(false) // 11e : hors top 10, non affichée
  await cap(page, 'RC-03_hors_top10')
})

test('RC-04 Égalité : même rang', async ({ request, browser }) => {
  const s = await seance(request, 'q1')
  const page = await ouvrir(browser, s.idSession, s.ps[3].jeton)
  await expect(page.getByLabel('Votre position').first()).toContainText('P3')
  const l2 = (await page.locator('li', { hasText: 'P2' }).first().innerText()).replace(/\n+/g, ' ')
  const l3 = (await page.locator('li', { hasText: 'P3' }).first().innerText()).replace(/\n+/g, ' ')
  console.log('RC-04', l2, '||', l3)
  expect(l2.match(/^\d+/)?.[0]).toBe('3'); expect(l3.match(/^\d+/)?.[0]).toBe('3')
  await expect(page.getByText('ex aequo')).toBeVisible()
  await cap(page, 'RC-04_egalite')
})

test('RC-05 Mise à jour sans recharger', async ({ request, browser }) => {
  const s = await seance(request, 'q1')
  const page = await ouvrir(browser, s.idSession, s.ps[11].jeton)
  await expect(page.getByLabel('Votre position').first()).toContainText('P11')
  const avant = await page.getByLabel('Votre position').first().innerText()
  sql(`UPDATE reponses SET points = 5000 WHERE participant_id = ${s.ps[11].id}`)
  await s.suivante() // clôt Q2 → nouveau classement
  await expect(page.getByLabel('Votre position').first()).toContainText('1er', { timeout: 10_000 })
  console.log('RC-05 avant/après:', avant.replace(/\n+/g, ' '), '->', (await page.getByLabel('Votre position').first().innerText()).replace(/\n+/g, ' '))
  await cap(page, 'RC-05_apres_maj')
})

test('RC-06 Podium en fin de quiz', async ({ request, browser }) => {
  const s = await seance(request, 'fin')
  expect((await (await request.get(`${API}/sessions/${s.idSession}`)).json()).etat).toBe('TERMINEE')
  const page = await ouvrir(browser, s.idSession, s.ps[0].jeton)
  await expect(page.getByRole('heading', { name: 'Classement final' })).toBeVisible()
  await expect(page.getByText('La séance est terminée : ce classement est définitif.')).toBeVisible()
  await cap(page, 'RC-06_podium')
})

test('RC-07 Rouvrir après la séance', async ({ request, browser }) => {
  const s = await seance(request, 'fin')
  const page = await ouvrir(browser, s.idSession, s.ps[5].jeton)
  await expect(page.getByRole('heading', { name: 'Classement final' })).toBeVisible()
  await page.reload()
  await expect(page.getByRole('heading', { name: 'Classement final' })).toBeVisible()
  await expect(page.getByLabel('Votre position').first()).toContainText('P5')
  await cap(page, 'RC-07_reouvert')
})

test('RC-08 Cumulé (à clarifier)', async ({ request, browser }) => {
  const s = await seance(request, 'q1')
  const page = await ouvrir(browser, s.idSession, s.ps[0].jeton)
  await expect(page.getByText('Cumulé')).toHaveCount(0)
  test.info().annotations.push({ type: 'NT', description: 'Cahier §3 : classement cumulé « à valider avec le client ». Observation : aucun onglet « Cumulé » affiché.' })
})

test('RC-09 Coupure réseau', async () => { test.skip(true, 'Manuel – à faire par Zeki (coupure réseau réelle)') })

test('RC-10 Droits', async ({ request, browser }) => {
  const s = await seance(request, 'q1')
  const autre = await seance(request, 'q1')
  const get = (id: number, jeton: string) => request.get(`${API}/sessions/${id}/classement`, { headers: { Authorization: `Bearer ${jeton}` } }).then((r) => r.status())
  const codes = [await get(s.idSession, autre.ps[0].jeton), await get(s.idSession, 'jeton-invalide'), await get(999999, s.ps[0].jeton)]
  console.log('RC-10 API autre session / invalide / inconnue ->', codes.join(' '))
  expect(codes).toEqual([403, 401, 404])
  const { page } = await ecranEtudiant(browser, s.idSession, 'jeton-invalide')
  await page.goto(`/seance/${s.idSession}/classement`)
  await expect(page.getByRole('alert')).toBeVisible()
  console.log('RC-10 UI jeton invalide:', (await page.getByRole('alert').innerText()).replace(/\n+/g, ' '))
  await cap(page, 'RC-10_jeton_invalide')
  const ctx = await browser.newContext({ baseURL: 'http://localhost:5173' }) // navigateur qui n'a pas rejoint
  const p2 = await ctx.newPage(); await p2.goto(`/seance/${s.idSession}/classement`)
  await expect(p2.getByRole('alert')).toBeVisible()
  await cap(p2, 'RC-10_non_participant')
})
