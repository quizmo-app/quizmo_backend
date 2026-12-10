import { test, expect, type Page } from '@playwright/test'
import { API, cap, captureSurEchec, creerCours, creerQuiz, getQuiz, agirComme, sql, token, QCM } from '../lib/api'

captureSurEchec(test)
// Cahier CU1.7 : C1 = PDF 10 p, Q1 après la page 3 (3 QCM, 20 s), Q2 après la page 8.
let c: number, q1: number, q2: number, qs1: number[]
test.beforeEach(async ({ request }) => {
  c = await creerCours(request, 'C1', 10)
  const a = await creerQuiz(request, c, 'Q1', 3)
  q1 = a.idQuiz
  qs1 = a.questions.map((q) => q.idQuestion)
  q2 = (await creerQuiz(request, c, 'Q2', 8, [QCM('Autre ?')])).idQuiz
})
const edit = (id = q1) => `/cours/${c}/quiz/${id}/modifier`
const editeur = () => `/cours/${c}/editer`
async function gererPage(page: Page) { await page.goto(editeur()); await expect(page.getByRole('heading', { level: 1 })).toBeVisible() }

test('R17-01 Modifier le titre et la durée', async ({ page, request }) => {
  await page.goto(edit())
  await page.getByLabel('Titre du quiz').fill('Q1 modifié')
  await page.getByLabel('Durée par défaut des questions (secondes)').fill('30')
  await cap(page, 'R17-01_avant_enregistrement')
  await page.getByRole('button', { name: 'Enregistrer', exact: true }).click()
  await expect(page).toHaveURL(editeur())
  await expect(page.getByText('Q1 modifié').first()).toBeVisible()
  await page.goto(edit())
  await expect(page.getByLabel('Titre du quiz')).toHaveValue('Q1 modifié')
  await expect(page.getByLabel('Durée par défaut des questions (secondes)')).toHaveValue('30')
  const b = await (await getQuiz(request, q1)).json()
  expect([b.titre, b.dureeDefaut]).toEqual(['Q1 modifié', 30])
})

test('R17-02 Ajouter, supprimer, réordonner des questions', async ({ page, request }) => {
  await page.goto(edit())
  await page.getByRole('button', { name: '+ Question QCM' }).click()
  const n = page.locator('fieldset').count()
  const dern = page.locator('fieldset').last()
  await dern.getByText('Énoncé').locator('xpath=following-sibling::input[1]').fill('Question ajoutée ?')
  const opts = dern.getByPlaceholder('Libellé de la réponse')
  await opts.nth(0).fill('Oui'); await opts.nth(1).fill('Non')
  await dern.locator('input[type=radio]').first().check()
  await page.locator('fieldset').nth(2).getByRole('button', { name: 'Retirer la question' }).click() // supprime Q3
  await page.locator('fieldset').nth(0).getByRole('button', { name: '↓' }).click() // inverse Q1 et Q2
  await page.getByRole('button', { name: 'Enregistrer', exact: true }).click()
  await expect(page).toHaveURL(editeur())
  const b = await (await getQuiz(request, q1)).json()
  const enonces = b.questions.map((q: { enonce: string }) => q.enonce)
  expect(enonces).toEqual(['Écrire ?', 'Lire des données ?', 'Question ajoutée ?'])
  await page.goto(edit())
  await expect(page.locator('fieldset')).toHaveCount(3)
  await expect(page.locator('fieldset').first().locator('input').first()).toHaveValue('Écrire ?')
  void n
})

test('R17-03 Règles de gestion non respectées', async ({ page, request }) => {
  await page.goto(edit())
  await page.getByLabel('Titre du quiz').fill('')
  await page.getByLabel('Durée par défaut des questions (secondes)').fill('1')
  for (const cb of (await page.locator('fieldset').nth(1).locator('input[type=checkbox]').all()).slice(1)) if (await cb.isChecked()) await cb.uncheck() // Q2 : plus aucune bonne réponse
  await page.getByRole('button', { name: 'Enregistrer', exact: true }).click()
  await expect(page.getByRole('alert').first()).toBeVisible()
  await cap(page, 'R17-03_erreurs')
  await expect(page.locator('fieldset').nth(1).getByRole('alert')).toBeVisible()
  console.log('ALERTES R17-03:', JSON.stringify(await page.getByRole('alert').allInnerTexts()))
  const b = await (await getQuiz(request, q1)).json()
  expect(b.titre).toBe('Q1')
})

test('R17-04 Correction après erreur (pas de doublon)', async ({ page, request }) => {
  await page.goto(edit())
  await page.getByLabel('Titre du quiz').fill('')
  await page.getByRole('button', { name: 'Enregistrer', exact: true }).click()
  await expect(page.getByRole('alert').first()).toBeVisible()
  await page.getByLabel('Titre du quiz').fill('Q1 corrigé')
  await page.getByRole('button', { name: 'Enregistrer', exact: true }).click()
  await expect(page).toHaveURL(editeur())
  const l = await (await request.get(`${API}/cours/${c}/quiz`)).json()
  expect(l.filter((q: { titre: string }) => q.titre.startsWith('Q1'))).toHaveLength(1)
  expect(l.map((q: { titre: string }) => q.titre)).toContain('Q1 corrigé')
})

test('R17-05 Quiz d\'un autre enseignant', async ({ page, request }) => {
  await agirComme(page, 'prof_b')
  const r = await request.get(`${API}/quiz/${q1}`, { headers: { Authorization: `Bearer ${token('prof_b')}` } })
  console.log('API GET quiz avec jeton B ->', r.status(), await r.text())
  page.on('response', (x) => x.url().includes('/api/') && console.log('  réponse', x.status(), x.url()))
  await page.goto(edit())
  await expect(page.getByText(/n’est pas accessible|pas accessible/)).toBeVisible()
  await cap(page, 'R17-05_B_modifie_Q1')
  expect((await (await getQuiz(request, q1)).json()).titre).toBe('Q1')
})

test('R17-06 Quiz inexistant', async ({ page }) => {
  await page.goto(edit(9999))
  await expect(page.getByText(/pas accessible|ne se charge pas/)).toBeVisible()
  await cap(page, 'R17-06_quiz_9999')
})

test('R17-07 Sans session', async ({ page }) => {
  await agirComme(page, 'enseignantA', -60) // jeton expiré
  await page.goto(edit())
  await page.waitForLoadState('networkidle')
  await cap(page, 'R17-07_sans_session')
  await expect(page.getByText('Session expirée')).toBeVisible()
  await page.getByRole('button', { name: 'Se reconnecter' }).click()
  await expect(page).toHaveURL(/\/connexion/)
})

test('R17-08 Cours en séance : modifier Q1', async ({ page, request }) => {
  await request.get(`${API}/cours/${c}/presentation`) // démarre la présentation (API)
  await page.goto(edit())
  await page.getByLabel('Titre du quiz').fill('Q1 en séance')
  await page.getByRole('button', { name: 'Enregistrer', exact: true }).click()
  await expect(page.getByRole('alert').filter({ hasText: /séance|présentation|verrouill/i })).toBeVisible()
  await cap(page, 'R17-08_cours_en_seance')
  expect((await (await getQuiz(request, q1)).json()).titre).toBe('Q1')
})

test('R17-09 Déplacer un quiz (page 3 -> page 5)', async ({ page }) => {
  await gererPage(page)
  await cap(page, 'R17-09_avant')
  await page.getByRole('listitem').filter({ hasText: 'Q1' }).first().getByLabel('Après la page', { exact: true }).selectOption('5')
  await page.getByRole('button', { name: 'Enregistrer la structure' }).click()
  await expect(page.getByRole('list', { name: 'Après la page 5' })).toContainText('Q1')
  await page.reload()
  await expect(page.getByRole('list', { name: 'Après la page 5' })).toContainText('Q1')
  await expect(page.getByRole('list', { name: 'Après la page 3' })).toHaveCount(0)
  await cap(page, 'R17-09_apres')
})

test('R17-10 Position invalide (page 0 puis page 11)', async ({ page }) => {
  await gererPage(page)
  const sel = page.getByRole('listitem').filter({ hasText: 'Q1' }).first().getByLabel('Après la page', { exact: true })
  const valeurs = await sel.locator('option').evaluateAll((o) => o.map((x) => (x as HTMLOptionElement).value))
  console.log('options Après la page:', valeurs.join(','))
  expect(valeurs).not.toContain('0'); expect(valeurs).not.toContain('11')
  await expect(page.getByRole('list', { name: 'Après la page 3' })).toContainText('Q1')
  await cap(page, 'R17-10_options')
})

test('R17-11 Supprimer avec confirmation', async ({ page, request }) => {
  await gererPage(page)
  await page.getByRole('button', { name: /Supprimer le quiz « Q2 »/ }).click()
  await cap(page, 'R17-11_confirmation')
  await page.getByRole('button', { name: 'Supprimer le quiz', exact: true }).click()
  await expect(page.getByText('Q2', { exact: true })).toHaveCount(0)
  expect((await getQuiz(request, q2)).status()).toBe(404)
  expect(sql(`SELECT COUNT(*) FROM questions WHERE quiz_id=${q2}`)[0][0]).toBe(0)
  expect(sql(`SELECT COUNT(*) FROM insertions WHERE id_quiz=${q2}`)[0][0]).toBe(0)
  await cap(page, 'R17-11_apres')
})

test('R17-12 Supprimer puis annuler', async ({ page, request }) => {
  const deletes: string[] = []
  page.on('request', (r) => { if (r.method() === 'DELETE') deletes.push(r.url()) })
  await gererPage(page)
  await page.getByRole('button', { name: /Supprimer le quiz « Q2 »/ }).click()
  await page.getByRole('button', { name: 'Conserver le quiz' }).click()
  await expect(page.getByText('Q2', { exact: true })).toBeVisible()
  expect(deletes).toEqual([])
  expect((await getQuiz(request, q2)).status()).toBe(200)
})

test('R17-13 Supprimer en séance', async ({ page, request }) => {
  await gererPage(page)
  await request.get(`${API}/cours/${c}/presentation`) // séance démarrée après l'affichage de l'éditeur
  await page.getByRole('button', { name: /Supprimer le quiz « Q2 »/ }).click()
  await page.getByRole('button', { name: 'Supprimer le quiz', exact: true }).click()
  await page.waitForLoadState('networkidle')
  await cap(page, 'R17-13_suppression_en_seance')
  expect((await getQuiz(request, q2)).status()).toBe(200)
  await expect(page.getByRole('alertdialog').or(page.getByRole('alert')).filter({ hasText: /séance|présentation/i }).first()).toBeVisible()
})

test('R17-14 Supprimer le quiz d\'un autre', async ({ page, request }) => {
  await gererPage(page)
  await agirComme(page, 'prof_b') // bascule la session sur B avant de confirmer
  await page.getByRole('button', { name: /Supprimer le quiz « Q1 »/ }).click()
  await page.getByRole('button', { name: 'Supprimer le quiz', exact: true }).click()
  await page.waitForLoadState('networkidle')
  await cap(page, 'R17-14_B_supprime_Q1')
  expect((await getQuiz(request, q1)).status()).toBe(200)
})
