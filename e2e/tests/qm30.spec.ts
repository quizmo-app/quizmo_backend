import { test, expect, type Page } from '@playwright/test'
import { API, cap, captureSurEchec, creerCours, creerQuiz, getQuiz, agirComme, sql, lancerSeance, ajouterImage, entetesB } from '../lib/api'

captureSurEchec(test)
// Cahier QM-30 : C1 10 p, Q1 après la page 3 (3 QCM dont une avec image, déjà joué), C2 de A (5 p), CB de B.
let c1: number, c2: number, cb: number, q1: number, qs: number[], C2: string
let n = 0 // la base n'est pas vidée entre les tests : titres de cours uniques
test.beforeEach(async ({ request }) => {
  const u = `#${++n}-${Math.random().toString(36).slice(2, 6)}`
  C2 = `C2 ${u}`
  c1 = await creerCours(request, `C1 ${u}`, 10)
  c2 = await creerCours(request, C2, 5)
  cb = await creerCours(request, `CB ${u}`, 5, entetesB())
  const a = await creerQuiz(request, c1, 'Q1', 3)
  q1 = a.idQuiz; qs = a.questions.map((q) => q.idQuestion)
  const img = await ajouterImage(request, qs[0])
  expect(img.status()).toBe(200)
})
const editeur = (c = c1) => `/cours/${c}/editer`
const dupliquer = async (page: Page, cible?: string, position?: string) => {
  await page.goto(editeur())
  await page.getByRole('button', { name: /Dupliquer le quiz « Q1 »/ }).click()
  const d = page.getByRole('dialog')
  if (cible) await d.getByLabel('Cours cible').selectOption({ label: cible })
  if (position) await d.getByLabel('Position').selectOption({ label: position })
  return d
}
const confirmer = (page: Page) => page.getByRole('dialog').getByRole('button', { name: 'Dupliquer', exact: true }).click()
const liste = async (request: any, c: number) => (await (await request.get(`${API}/cours/${c}/quiz`)).json()) as { idQuiz: number; titre: string }[]
const apres = async (request: any, c: number, id: number) => {
  const s = await (await request.get(`${API}/cours/${c}`)).json(); return s
}

test('RDUP-01 Dupliquer dans le même cours', async ({ page, request }) => {
  await dupliquer(page)
  await cap(page, 'RDUP-01_dialogue')
  await confirmer(page)
  await expect(page).toHaveURL(/\/quiz\/\d+\/modifier/)
  await expect(page.getByRole('heading', { level: 1 })).toHaveText('Q1 (Copie)')
  await page.getByRole('link', { name: /Retour au cours/ }).click()
  await expect(page.getByRole('list', { name: 'Après la page 3' })).toContainText('Q1 (Copie)')
  await cap(page, 'RDUP-01_editeur')
  void apres
})

test('RDUP-02 Dupliquer vers un autre cours', async ({ page, request }) => {
  await dupliquer(page, C2, 'Après la page 2')
  await confirmer(page)
  await expect(page).toHaveURL(/\/quiz\/\d+\/modifier/)
  await page.goto(editeur(c2))
  await expect(page.getByRole('list', { name: 'Après la page 2' })).toContainText('Q1 (Copie)')
  await page.goto(editeur(c1))
  await expect(page.getByRole('list', { name: 'Après la page 3' })).toContainText('Q1')
  await expect(page.getByRole('list', { name: 'Après la page 3' })).not.toContainText('Q1 (Copie)')
  await cap(page, 'RDUP-02_C2')
})

test('RDUP-03 Autre cours sans page : fin de support', async ({ page }) => {
  await dupliquer(page, C2)
  await confirmer(page)
  await expect(page).toHaveURL(/\/quiz\/\d+\/modifier/)
  await page.goto(editeur(c2))
  await expect(page.getByRole('list', { name: 'Après la page 5' })).toContainText('Q1 (Copie)')
  await cap(page, 'RDUP-03_fin_de_support')
})

async function copier(page: Page) {
  await dupliquer(page); await confirmer(page)
  await expect(page).toHaveURL(/\/quiz\/(\d+)\/modifier/)
  return Number(page.url().match(/quiz\/(\d+)\//)![1])
}
const strip = (q: any) => q.questions.map((x: any) => ({ enonce: x.enonce, duree: x.duree, type: x.type, configuration: x.configuration, image: !!x.image }))

test('RDUP-04 Contenu copié', async ({ page, request }) => {
  const copie = await copier(page)
  const a = await (await getQuiz(request, q1)).json(), b = await (await getQuiz(request, copie)).json()
  expect(copie).not.toBe(q1)
  expect(strip(b)).toEqual(strip(a))
  expect(a.questions[0].image).toBeTruthy(); expect(b.questions[0].image).toBeTruthy()
})

test('RDUP-05 Indépendance (copie)', async ({ page, request }) => {
  const copie = await copier(page)
  await page.getByLabel('Titre du quiz').fill('Copie modifiée')
  await page.getByRole('button', { name: 'Enregistrer', exact: true }).click()
  await expect(page).toHaveURL(editeur())
  await page.getByRole('button', { name: /Supprimer le quiz « Copie modifiée »/ }).click()
  await page.getByRole('button', { name: 'Supprimer le quiz', exact: true }).click()
  await expect(page.getByRole('button', { name: /Supprimer le quiz « Copie modifiée »/ })).toHaveCount(0)
  const a = await (await getQuiz(request, q1)).json()
  expect(a.titre).toBe('Q1'); expect(a.questions).toHaveLength(3)
  expect((await getQuiz(request, copie)).status()).toBe(404)
})

test('RDUP-06 Indépendance (source)', async ({ page, request }) => {
  const copie = await copier(page)
  await page.goto(`/cours/${c1}/quiz/${q1}/modifier`)
  await page.getByLabel('Titre du quiz').fill('Q1 changé')
  await page.getByRole('button', { name: 'Enregistrer', exact: true }).click()
  await expect(page).toHaveURL(editeur())
  expect((await (await getQuiz(request, copie)).json()).titre).toBe('Q1 (Copie)')
})

test('RDUP-07 Image supprimée sur la source (vérifié par API, pas d\'UI image dans cette branche)', async ({ page, request }) => {
  const copie = await copier(page)
  const del = await request.delete(`${API}/questions/${qs[0]}/image`)
  expect(del.status()).toBe(204)
  const b = await (await getQuiz(request, copie)).json()
  expect(b.questions[0].image).toBeTruthy()
  const r = await request.get(`${API}${(b.questions[0].image.urlRelative ?? '').replace(/^\/api/, '')}`)
  console.log('GET image de la copie ->', r.status())
  expect(r.status()).toBe(200)
})

test('RDUP-08 Pas d\'historique copié', async ({ page, request }) => {
  const s = await lancerSeance(request, c1, 4) // Q1 "déjà joué" : séance lancée via l'API
  await request.post(`${API}/sessions/${s.idSession}/annuler`)
  await request.post(`${API}/cours/${c1}/presentation/terminer`)
  const copie = await copier(page)
  expect(sql(`SELECT COUNT(*) FROM quiz_sessions WHERE quiz_id=${copie}`)[0][0]).toBe(0)
  expect(sql(`SELECT COUNT(*) FROM quiz_sessions WHERE quiz_id=${q1}`)[0][0]).toBeGreaterThan(0)
})

test('RDUP-09 Quiz source d\'un autre', async ({ page, request }) => {
  await dupliquer(page)
  await agirComme(page, 'prof_b')
  await confirmer(page)
  await page.waitForLoadState('networkidle')
  await cap(page, 'RDUP-09_B_duplique_Q1')
  expect((await liste(request, c1)).map((q) => q.titre)).toEqual(['Q1'])
  await expect(page.getByRole('dialog').getByRole('alert')).toBeVisible()
})

test('RDUP-10 Cours cible d\'un autre', async ({ page, request }) => {
  const d = await dupliquer(page)
  const options = await d.getByLabel('Cours cible').locator('option').allInnerTexts()
  console.log('Cours cibles proposés:', options.join(' | '))
  await cap(page, 'RDUP-10_cours_cibles')
  expect(options.join(' ')).not.toContain('CB ')
  expect((await (await request.get(`${API}/cours/${cb}/quiz`, { headers: entetesB() })).json()).length).toBe(0)
})

test('RDUP-11 Source ou cible inexistant', async ({ page, request }) => {
  await dupliquer(page, C2)
  const dc = await request.delete(`${API}/cours/${c2}`) // la cible disparaît pendant que le dialogue est ouvert
  console.log('DELETE cours cible ->', dc.status())
  expect(dc.status()).toBe(204)
  await confirmer(page)
  await page.waitForLoadState('networkidle')
  await cap(page, 'RDUP-11_cible_inexistante')
  await expect(page.getByRole('dialog').getByRole('alert')).toBeVisible()
  // source inexistante
  await page.goto(editeur()); await page.getByRole('button', { name: /Dupliquer le quiz « Q1 »/ }).click()
  await request.delete(`${API}/quiz/${q1}`)
  await confirmer(page)
  await page.waitForLoadState('networkidle')
  await cap(page, 'RDUP-11_source_inexistante')
  await expect(page.getByRole('dialog').getByRole('alert')).toBeVisible()
})

test('RDUP-12 Sans session', async ({ page, request }) => {
  await dupliquer(page)
  await agirComme(page, 'enseignantA', -60)
  await confirmer(page)
  await expect(page).toHaveURL(/\/connexion/)
  await cap(page, 'RDUP-12_sans_session')
  expect((await liste(request, c1)).length).toBe(1)
})

test('RDUP-13 Page cible inexistante (à clarifier : NT)', async ({ page }) => {
  const d = await dupliquer(page, C2)
  const pages = await d.getByLabel('Position').locator('option').allInnerTexts()
  console.log('Positions proposées pour C2:', pages.join(' | '))
  test.skip(true, 'Cahier : à clarifier. Le dialogue ne propose que les pages existantes (la page 50 est inatteignable).')
})
