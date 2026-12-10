import { test, expect, type Page } from '@playwright/test'
import { BRANCH, API, cap, captureSurEchec, creerCours, creerQuiz, agirComme, sql, ajouterImage, entetesB, fichiersImages, fixture } from '../lib/api'

captureSurEchec(test)
// Cahier QM-26 : quiz Q1 de A (3 questions) ; images dans e2e/fixtures (voir make_fixtures.py).
let c: number, base: string[] = []
// La base et le stockage ne sont pas vidés entre les tests : on ne compte que les fichiers créés par le test.
const nouveaux = () => fichiersImages().filter((f) => !base.includes(f))
test.beforeEach(async ({ request }) => { base = fichiersImages(); c = await creerCours(request, `C-${Math.random().toString(36).slice(2, 6)}`, 5) })

/** Crée un quiz de 3 QCM par l'UI ; `drafts[i]` = image choisie dans le formulaire (envoyée à l'enregistrement).
 *  S'il y a au moins une image à envoyer, l'écran « Images du quiz » s'ouvre ensuite. */
async function creerQuizUI(page: Page, drafts: Record<number, string> = {}, attendreEtape = true) {
  await page.goto(`/cours/${c}`)
  await page.getByRole('button', { name: 'Insérer un quiz', exact: true }).click()
  await page.getByLabel('Titre du quiz').fill('Q1')
  await page.getByLabel('Après la page', { exact: true }).fill('2')
  for (let i = 1; i <= 3; i++) {
    await page.getByRole('button', { name: '+ Question QCM' }).click()
    const f = page.locator('fieldset').nth(i - 1)
    await f.getByText('Énoncé').locator('xpath=following-sibling::input[1]').fill(`Question ${i} ?`)
    const o = f.getByPlaceholder('Libellé de la réponse')
    await o.nth(0).fill('Oui'); await o.nth(1).fill('Non')
    await f.locator('input[type=radio]').first().check()
    if (drafts[i]) await f.locator('input[type=file]').setInputFiles(fixture(drafts[i]))
  }
  if (!attendreEtape) return
  await page.getByRole('button', { name: 'Enregistrer', exact: true }).click()
  await expect(page.getByRole('heading', { name: /Images du quiz/ })).toBeVisible()
}
const carte = (page: Page, i: number) => page.locator('ol > li').nth(i)
const remplacer = (page: Page, i: number, fichier: string) => carte(page, i).locator('input[type=file]').setInputFiles(fixture(fichier))
const imageCarte = (page: Page, i: number) => carte(page, i).getByRole('img', { name: `Image de la question ${i + 1}` })

test('RIMG-01 Ajouter un PNG (1 Mo)', async ({ page }) => {
  await creerQuizUI(page, { 1: 'png_1mo.png' })
  await expect(imageCarte(page, 0)).toBeVisible()
  await carte(page, 0).getByRole('button', { name: 'Aperçu étudiant' }).click()
  await expect(carte(page, 0).getByRole('img', { name: 'Illustration de la question' })).toBeVisible()
  await cap(page, 'RIMG-01_miniature_et_apercu')
  expect(nouveaux()).toHaveLength(1)
})

test('RIMG-02 Autres formats (JPEG, WebP, SVG)', async ({ page }) => {
  await creerQuizUI(page, { 1: 'image.jpg', 2: 'image.webp', 3: 'image.svg' })
  for (let i = 0; i < 3; i++) await expect(imageCarte(page, i)).toBeVisible()
  await cap(page, 'RIMG-02_formats')
  expect(nouveaux()).toHaveLength(3)
})

test('RIMG-03 PNG de 5 Mo pile', async ({ page }) => {
  await creerQuizUI(page, { 1: 'png_5mo_pile.png' })
  await expect(imageCarte(page, 0)).toBeVisible({ timeout: 20_000 })
})

test('RIMG-04 PNG de 5 Mo + 1 octet', async ({ page }) => {
  await creerQuizUI(page, { 1: 'png_5mo_plus1.png' }, false)
  await expect(page.locator('fieldset').first().getByRole('alert')).toContainText(/5 Mo/)
  await cap(page, 'RIMG-04_trop_lourd')
  expect(nouveaux()).toHaveLength(0)
})

test('RIMG-05 Format refusé (GIF, PDF)', async ({ page }) => {
  await creerQuizUI(page, { 1: 'image.gif' }, false)
  const f = page.locator('fieldset').first()
  await expect(f.getByRole('alert')).toContainText(/PNG, JPEG, WebP ou SVG/)
  await cap(page, 'RIMG-05_gif')
  await f.locator('input[type=file]').setInputFiles(fixture('document.pdf'))
  await expect(f.getByRole('alert')).toContainText(/PNG, JPEG, WebP ou SVG/)
  await cap(page, 'RIMG-05_pdf')
  expect(nouveaux()).toHaveLength(0)
})

test('RIMG-06 Fausse extension (.exe renommé .png)', async ({ page }) => {
  await creerQuizUI(page, { 1: 'faux.png' })
  await expect(carte(page, 0).getByRole('alert')).toBeVisible()
  console.log('RIMG-06 message:', await carte(page, 0).getByRole('alert').innerText())
  await cap(page, 'RIMG-06_fausse_extension')
  expect(nouveaux()).toHaveLength(0)
})

test('RIMG-07 Fichier corrompu (PNG tronqué)', async ({ page }) => {
  await creerQuizUI(page, { 1: 'tronque.png' })
  await expect(carte(page, 0).getByRole('alert')).toBeVisible()
  console.log('RIMG-07 message:', await carte(page, 0).getByRole('alert').innerText())
  await cap(page, 'RIMG-07_corrompu')
  expect(nouveaux()).toHaveLength(0)
})

test('RIMG-08 Stockage : UUID, URL relative', async ({ page }) => {
  await creerQuizUI(page, { 1: 'petite.png' })
  await expect(imageCarte(page, 0)).toBeVisible()
  const src = await imageCarte(page, 0).getAttribute('src')
  expect(src).toMatch(/^\/api\/medias\/[0-9a-f-]{36}$/)
  expect(nouveaux()).toEqual([src!.split('/').pop()])
})

test('RIMG-09 Remplacer une image', async ({ page }) => {
  await creerQuizUI(page, { 1: 'petite.png' })
  await expect(imageCarte(page, 0)).toBeVisible()
  const avant = nouveaux()
  await remplacer(page, 0, 'image.jpg')
  await expect.poll(() => nouveaux().join() !== avant.join()).toBe(true)
  const apres = nouveaux()
  expect(apres).toHaveLength(1); expect(apres[0]).not.toBe(avant[0])
  await expect(imageCarte(page, 0)).toHaveAttribute('src', `/api/medias/${apres[0]}`)
})

test('RIMG-10 Remplacer une image partagée avec une copie', async ({ page, request }) => {
  await creerQuizUI(page, { 1: 'petite.png' })
  await expect(imageCarte(page, 0)).toBeVisible()
  const avant = nouveaux()
  // Préparation (API/base) : une copie dont la question 1 pointe sur la même image — la duplication n'copie pas l'image (QM-30 RDUP-04).
  const idQuiz = sql(`SELECT id FROM quizzes ORDER BY id DESC LIMIT 1`)[0][0] as number
  const copie = await (await request.post(`${API}/quiz/${idQuiz}/dupliquer`, { data: { idCoursCible: c } })).json()
  const mediaId = sql(`SELECT media_id FROM question_medias qm JOIN questions q ON q.id=qm.question_id WHERE q.quiz_id=${idQuiz} AND q.position=1`)[0][0]
  sql(`INSERT OR REPLACE INTO question_medias(question_id, media_id) SELECT id, ${mediaId} FROM questions WHERE quiz_id=${copie.idQuiz} AND position=1`)
  await remplacer(page, 0, 'image.jpg')
  await expect.poll(() => nouveaux().length).toBe(2)
  expect(nouveaux()).toContain(avant[0]) // ancien fichier conservé
  const c2 = await (await request.get(`${API}/quiz/${copie.idQuiz}`)).json()
  expect(c2.questions[0].image.urlRelative).toBe(`/api/medias/${avant[0]}`)
  expect((await request.get(`${API}/medias/${avant[0]}`)).status()).toBe(200)
})

test('RIMG-11 Retirer l\'image', async ({ page }) => {
  await creerQuizUI(page, { 1: 'petite.png' })
  await expect(imageCarte(page, 0)).toBeVisible()
  await carte(page, 0).getByRole('button', { name: 'Retirer l’image' }).click()
  await expect(carte(page, 0).getByText('Aucune image pour cette question.')).toBeVisible()
  await expect.poll(() => nouveaux().length).toBe(0)
  await cap(page, 'RIMG-11_retiree')
})

test('RIMG-12 Quiz d\'un autre enseignant', async ({ page }) => {
  await creerQuizUI(page, { 1: 'petite.png' })
  await expect(imageCarte(page, 0)).toBeVisible()
  await agirComme(page, 'prof_b')
  await remplacer(page, 1, 'image.jpg')
  await expect(carte(page, 1).getByRole('alert')).toBeVisible()
  console.log('RIMG-12 message:', await carte(page, 1).getByRole('alert').innerText())
  await cap(page, 'RIMG-12_B_ajoute_image')
  expect(nouveaux()).toHaveLength(1) // seule l'image de A
})

test('RIMG-13 Question inexistante', async ({ page, request }) => {
  await creerQuizUI(page, { 1: 'petite.png' })
  await expect(imageCarte(page, 0)).toBeVisible()
  const idQuiz = sql(`SELECT id FROM quizzes ORDER BY id DESC LIMIT 1`)[0][0]
  await request.delete(`${API}/quiz/${idQuiz}`)
  await remplacer(page, 1, 'image.jpg')
  await expect(carte(page, 1).getByRole('alert')).toBeVisible()
  console.log('RIMG-13 message:', await carte(page, 1).getByRole('alert').innerText())
  await cap(page, 'RIMG-13_question_inexistante')
})

test('RIMG-14 Sans session', async ({ page }) => {
  await creerQuizUI(page, { 1: 'petite.png' })
  await expect(imageCarte(page, 0)).toBeVisible()
  await agirComme(page, 'enseignantA', -60)
  await remplacer(page, 1, 'image.jpg')
  await page.waitForLoadState('networkidle')
  await cap(page, 'RIMG-14_sans_session')
  const alerte = await carte(page, 1).getByRole('alert').allInnerTexts().catch(() => [])
  console.log('RIMG-14 url:', page.url(), 'alerte:', JSON.stringify(alerte))
  expect(/\/connexion/.test(page.url()) || alerte.some((t) => /session|connect/i.test(t))).toBe(true)
  expect(nouveaux()).toHaveLength(1)
})

test('RIMG-15 Erreur d\'écriture (panne disque/base simulée)', async () => {
  test.skip(true, 'Non simulable depuis le navigateur sans modifier le serveur : couvert par pytest (test_rimg15_*).')
})

test('RIMG-16 SVG avec script', async ({ page, context }) => {
  await creerQuizUI(page, { 1: 'script.svg' })
  await expect(imageCarte(page, 0)).toBeVisible()
  await carte(page, 0).getByRole('button', { name: 'Aperçu étudiant' }).click()
  expect(await page.evaluate(() => (window as any).__pwned)).toBeUndefined()
  const src = await imageCarte(page, 0).getAttribute('src')
  const p2 = await context.newPage()
  p2.setDefaultTimeout(8000)
  const rep = await p2.goto(`http://localhost:5173${src}`)
  console.log('RIMG-16 en-têtes:', JSON.stringify(await rep!.allHeaders()))
  await p2.waitForTimeout(800)
  expect(await p2.title()).not.toBe('PWNED')
  await p2.screenshot({ path: `captures/${BRANCH}/RIMG-16_url_directe.png` })
})
