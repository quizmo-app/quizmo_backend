import { test, expect } from '@playwright/test'
import { API, cap, captureSurEchec, creerCours, creerQuiz, agirComme, sql, ajouterImage } from '../lib/api'

captureSurEchec(test)
// Cahier CU1.10 : Q1 = 3 QCM (dont une avec image), 20 s. A propriétaire, B autre enseignant.
let c: number, q1: number
test.beforeEach(async ({ request }) => {
  c = await creerCours(request, `C-${Math.random().toString(36).slice(2, 6)}`, 10)
  const a = await creerQuiz(request, c, 'Q1', 3)
  q1 = a.idQuiz
  expect((await ajouterImage(request, a.questions[0].idQuestion)).status()).toBe(200)
})
const apercu = (id = q1) => `/cours/${c}/quiz/${id}/apercu`
async function ouvrirDepuisEditeur(page: import('@playwright/test').Page) {
  await page.goto(`/cours/${c}/editer`)
  await page.getByRole('button', { name: /Prévisualiser le quiz « Q1 »/ }).click()
  await expect(page).toHaveURL(new RegExp(`/quiz/${q1}/apercu`))
}

test('R110-01 Ouvrir l\'aperçu', async ({ page }) => {
  await ouvrirDepuisEditeur(page)
  await expect(page.getByText('Lire des données ?')).toBeVisible()
  await expect(page.locator('main img[src^="/api/medias/"]')).toBeVisible()
  await expect(page.getByRole('button', { name: 'SELECT' })).toBeVisible()
  await expect(page.getByRole('button', { name: 'DELETE' })).toBeVisible()
  await expect(page.getByRole('timer')).toBeVisible()
  await cap(page, 'R110-01_premiere_question')
})

test('R110-02 Naviguer', async ({ page }) => {
  await page.goto(apercu())
  const enonces = ['Lire des données ?', 'Écrire ?', 'Encore lire ?']
  for (const [i, e] of enonces.entries()) {
    await expect(page.getByText(e, { exact: true })).toBeVisible()
    if (i < 2) await page.getByRole('button', { name: 'Question suivante' }).click()
  }
  for (const e of [...enonces].reverse().slice(1)) {
    await page.getByRole('button', { name: 'Question précédente' }).click()
    await expect(page.getByText(e, { exact: true })).toBeVisible()
  }
})

test('R110-03 Bonne réponse', async ({ page }) => {
  await page.goto(apercu())
  await page.getByRole('button', { name: 'SELECT' }).click()
  await page.getByRole('button', { name: 'Valider ma réponse' }).click()
  await expect(page.getByText('Réponse correcte')).toBeVisible()
  await cap(page, 'R110-03_correcte')
})

test('R110-04 Mauvaise réponse', async ({ page }) => {
  await page.goto(apercu())
  await page.getByRole('button', { name: 'DELETE' }).click()
  await page.getByRole('button', { name: 'Valider ma réponse' }).click()
  await expect(page.getByText('Réponse incorrecte')).toBeVisible()
  await expect(page.getByText('✓ Bonne réponse')).toBeVisible()
  await cap(page, 'R110-04_incorrecte')
})

test('R110-05 Aucune trace', async ({ page }) => {
  const avant = ['participants', 'reponses', 'quiz_sessions', 'leaderboards'].map((t) => sql(`SELECT COUNT(*) FROM ${t}`)[0][0])
  await ouvrirDepuisEditeur(page)
  await page.getByRole('button', { name: 'SELECT' }).click()
  await page.getByRole('button', { name: 'Valider ma réponse' }).click()
  await page.getByRole('button', { name: 'Question suivante' }).click()
  await page.getByRole('button', { name: 'Question précédente' }).click()
  await page.getByRole('button', { name: 'Fermer l’aperçu' }).click()
  await expect(page).toHaveURL(`/cours/${c}/editer`)
  const apres = ['participants', 'reponses', 'quiz_sessions', 'leaderboards'].map((t) => sql(`SELECT COUNT(*) FROM ${t}`)[0][0])
  expect(apres).toEqual(avant)
})

test('R110-06 Fin du minuteur (à clarifier : NT)', async () => {
  test.skip(true, 'Cahier : comportement du minuteur à 0 « à clarifier ».')
})

test('R110-07 Quiz d\'un autre enseignant', async ({ page }) => {
  await agirComme(page, 'prof_b')
  await page.goto(apercu())
  await expect(page.getByText('Ce quiz ne peut pas être prévisualisé')).toBeVisible()
  await cap(page, 'R110-07_B_apercu_Q1')
  await expect(page.getByText('Lire des données ?')).toHaveCount(0)
})

test('R110-08 Quiz inexistant', async ({ page }) => {
  await page.goto(apercu(9999))
  await expect(page.getByText('Ce quiz ne peut pas être prévisualisé')).toBeVisible()
  await cap(page, 'R110-08_quiz_9999')
})

test('R110-09 Sans session', async ({ page }) => {
  await agirComme(page, 'enseignantA', -60)
  await page.goto(apercu())
  await expect(page).toHaveURL(/\/connexion/)
  await cap(page, 'R110-09_connexion')
})
