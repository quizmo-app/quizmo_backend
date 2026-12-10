import { test, expect, type Page, type APIRequestContext, type Browser } from '@playwright/test'
import { API, cap, captureSurEchec, creerCours, creerQuiz, agirComme, sql, ajouterImage, lancerSeance } from '../lib/api'
import { ecranEtudiant, reculerChrono, pointsDe } from '../lib/live'

captureSurEchec(test)
// Cahier QM-7 : séance de Q1 (3 questions, 20 s). Écran enseignant = présentation du cours, écrans étudiants = contextes séparés.
let c: number, q1: number, qs: number[]
const uid = () => Math.random().toString(36).slice(2, 6)
test.beforeEach(async ({ request }) => {
  c = await creerCours(request, `C-${uid()}`, 6)
  const a = await creerQuiz(request, c, 'Q1', 2)
  q1 = a.idQuiz; qs = a.questions.map((q) => q.idQuestion)
  expect((await ajouterImage(request, qs[0])).status()).toBe(200)
})
type Etu = { page: Page; jeton: string; id: number }
/** Lance Q1 (écran enseignant), ajoute les étudiants (base : pas de route « rejoindre »), démarre le quiz. */
async function preparer(teacher: Page, request: APIRequestContext, browser: Browser, pseudos: string[], opts: { decalage?: number } = {}) {
  await request.get(`${API}/cours/${c}/presentation`)
  await request.put(`${API}/cours/${c}/presentation/position`, { data: { position: 3 } })
  await teacher.goto(`/cours/${c}/presenter`)
  await teacher.getByRole('button', { name: 'Lancer le quiz' }).click()
  await expect(teacher.getByText('Pour rejoindre le quiz, saisissez le code')).toBeVisible()
  const idSession = sql(`SELECT id FROM quiz_sessions ORDER BY id DESC LIMIT 1`)[0][0] as number
  const etu: Record<string, Etu> = {}
  const { execFileSync } = await import('node:child_process')
  for (const p of pseudos) {
    const r = JSON.parse(execFileSync('uv', ['run', 'python', 'e2e/seed.py', 'participant', process.env.QUIZMO_DB!, String(idSession), p], { cwd: new URL('../..', import.meta.url).pathname }).toString())
    const { page } = await ecranEtudiant(browser, idSession, r.jeton, { decalageHorlogeMs: p === pseudos[0] ? opts.decalage : undefined })
    etu[p] = { page, jeton: r.jeton, id: r.id }
  }
  await expect(teacher.getByRole('status').filter({ hasText: /connecté/ })).toContainText(`${pseudos.length} étudiant`, { timeout: 15_000 })
  await teacher.getByRole('button', { name: 'Démarrer le quiz' }).click()
  return { idSession, etu }
}
const demarrerQuestion = async (teacher: Page) => teacher.getByRole('button', { name: 'Démarrer la question' }).click()
const reponse = (p: Page, label = 'SELECT') => p.getByRole('button', { name: new RegExp(label) }).click()

test('RP-01 Démarrer une question', async ({ page, request, browser }) => {
  const { etu } = await preparer(page, request, browser, ['Alice', 'Bob'])
  await demarrerQuestion(page)
  await expect(page.getByRole('heading', { name: 'Lire des données ?' })).toBeVisible()
  await cap(page, 'RP-01_enseignant')
  for (const e of Object.values(etu)) {
    await expect(e.page.getByRole('heading', { name: 'Lire des données ?' })).toBeVisible()
    await expect(e.page.getByRole('button', { name: /SELECT/ })).toBeVisible()
    await expect(e.page.getByRole('button', { name: /DELETE/ })).toBeVisible()
    await expect(e.page.locator('img[src^="/api/medias/"]')).toBeVisible()
  }
  await cap(etu.Alice.page, 'RP-01_etudiant')
  expect(sql(`SELECT state FROM quiz_sessions ORDER BY id DESC LIMIT 1`)[0][0]).toBe('EN_COURS')
})

test('RP-02 Répondre dans le temps', async ({ page, request, browser }) => {
  const { etu } = await preparer(page, request, browser, ['Alice', 'Bob'])
  await demarrerQuestion(page)
  await reponse(etu.Alice.page)
  await expect(etu.Alice.page.getByText('Réponse enregistrée')).toBeVisible()
  await expect(page.getByText('1 / 2 réponse')).toBeVisible()
  await cap(page, 'RP-02_compteur')
})

test('RP-03 Doublon', async ({ page, request, browser }) => {
  const { etu } = await preparer(page, request, browser, ['Alice', 'Bob'])
  await demarrerQuestion(page)
  await reponse(etu.Alice.page)
  await expect(etu.Alice.page.getByText('Réponse enregistrée')).toBeVisible()
  await etu.Alice.page.getByRole('button', { name: /DELETE/ }).click({ force: true, timeout: 2000 }).catch(() => {})
  await etu.Alice.page.waitForTimeout(800)
  await cap(etu.Alice.page, 'RP-03_doublon')
  expect(sql(`SELECT COUNT(*) FROM reponses WHERE participant_id=${etu.Alice.id}`)[0][0]).toBe(1)
  await expect(page.getByText('1 / 2 réponse')).toBeVisible()
})

test('RP-04 Réponse tardive', async ({ page, request, browser }) => {
  const { idSession, etu } = await preparer(page, request, browser, ['Alice', 'Bob'])
  await demarrerQuestion(page)
  await expect(etu.Alice.page.getByRole('button', { name: /SELECT/ })).toBeEnabled()
  reculerChrono(idSession, 25) // le chrono du serveur est dépassé, l'écran de l'étudiant ne le sait pas encore
  await reponse(etu.Alice.page)
  await expect(etu.Alice.page.getByText(/refus|trop tard|temps/i).first()).toBeVisible({ timeout: 5000 })
  await cap(etu.Alice.page, 'RP-04_tardive')
  expect(sql(`SELECT COUNT(*) FROM reponses WHERE participant_id=${etu.Alice.id}`)[0][0]).toBe(0)
})

test('RP-05 Horloge serveur (téléphone décalé de +10 min)', async ({ page, request, browser }) => {
  const { idSession, etu } = await preparer(page, request, browser, ['Alice', 'Bob'], { decalage: 10 * 60_000 })
  await demarrerQuestion(page)
  await expect(etu.Alice.page.getByRole('button', { name: /SELECT/ })).toBeEnabled({ timeout: 8000 })
  await reponse(etu.Alice.page)
  await expect(etu.Alice.page.getByText('Réponse enregistrée')).toBeVisible()
  await cap(etu.Alice.page, 'RP-05_horloge_decalee')
  expect(sql(`SELECT COUNT(*) FROM reponses WHERE participant_id=${etu.Alice.id}`)[0][0]).toBe(1)
  void idSession
})

test('RP-06 Fin du chrono', async ({ page, request, browser }) => {
  const { idSession, etu } = await preparer(page, request, browser, ['Alice', 'Bob'])
  await demarrerQuestion(page)
  await reponse(etu.Alice.page); await reponse(etu.Bob.page, 'DELETE')
  // on laisse réellement le chrono (20 s) arriver à 0
  await expect(page.getByRole('region', { name: 'Résultats de la question' })).toBeVisible({ timeout: 35_000 })
  await expect(etu.Alice.page.getByText('Bonne réponse !')).toBeVisible()
  await expect(etu.Bob.page.getByText('Mauvaise réponse')).toBeVisible()
  await expect(etu.Alice.page.getByText(/\+\d+ points/)).toBeVisible()
  await cap(page, 'RP-06_enseignant'); await cap(etu.Alice.page, 'RP-06_etudiant')
  expect(sql(`SELECT state FROM quiz_sessions WHERE id=${idSession}`)[0][0]).toBe('EN_COURS')
})

test('RP-07 Clôture anticipée', async ({ page, request, browser }) => {
  const { etu } = await preparer(page, request, browser, ['Alice', 'Bob'])
  await demarrerQuestion(page)
  await reponse(etu.Alice.page); await reponse(etu.Bob.page, 'DELETE')
  await expect(page.getByText('Tout le monde a répondu.')).toBeVisible()
  await page.getByRole('button', { name: 'Clore maintenant' }).click()
  await expect(page.getByRole('region', { name: 'Résultats de la question' })).toBeVisible()
  await expect(etu.Alice.page.getByText('Bonne réponse !')).toBeVisible()
  await cap(page, 'RP-07_cloture')
})

test('RP-08 Points dégressifs', async ({ page, request, browser }) => {
  const { idSession, etu } = await preparer(page, request, browser, ['Alice', 'Bob', 'Carl'])
  await demarrerQuestion(page)
  await reponse(etu.Alice.page)
  await page.waitForTimeout(4000)
  await reponse(etu.Bob.page); await reponse(etu.Carl.page, 'DELETE')
  await page.getByRole('button', { name: 'Clore maintenant' }).click()
  await expect(etu.Carl.page.getByText('+0 points')).toBeVisible()
  const [a, b, d] = ['Alice', 'Bob', 'Carl'].map((p) => pointsDe(etu[p].id)[0])
  console.log('RP-08 points Alice (rapide), Bob (lent), Carl (faux):', a, b, d)
  expect(a).toBeGreaterThan(b); expect(a).toBeLessThanOrEqual(1000); expect(b).toBeGreaterThan(0); expect(d).toBe(0)
  void idSession
})

test('RP-09 Classement mis à jour', async ({ page, request, browser }) => {
  const { etu } = await preparer(page, request, browser, ['Alice', 'Bob'])
  await demarrerQuestion(page)
  await reponse(etu.Alice.page); await reponse(etu.Bob.page, 'DELETE')
  await page.getByRole('button', { name: 'Clore maintenant' }).click()
  const classement = page.locator('aside').filter({ hasText: 'Classement' })
  await expect(classement).toContainText('Alice')
  await expect(classement).toContainText('Bob')
  console.log('RP-09 classement:', (await classement.innerText()).replace(/\n+/g, ' | '))
  await cap(page, 'RP-09_classement')
})

test('RP-10 Transition invalide', async ({ page, request, browser }) => {
  const { idSession, etu } = await preparer(page, request, browser, ['Alice'])
  await demarrerQuestion(page)
  const enCours = await request.post(`${API}/sessions/${idSession}/questions/${qs[0]}/demarrer`)
  await reponse(etu.Alice.page)
  await page.getByRole('button', { name: 'Clore maintenant' }).click()
  await expect(page.getByRole('region', { name: 'Résultats de la question' })).toBeVisible()
  const close = await request.post(`${API}/sessions/${idSession}/questions/${qs[0]}/demarrer`)
  console.log('RP-10 redémarrer en cours ->', enCours.status(), '| redémarrer close ->', close.status())
  expect(enCours.status()).toBe(409); expect(close.status()).toBe(409)
})

test('RP-11 Droits', async ({ page, request, browser }) => {
  const { idSession } = await preparer(page, request, browser, ['Alice'])
  const url = `${API}/sessions/${idSession}/questions/${qs[0]}/demarrer`
  const { token } = await import('../lib/api')
  const b = await request.post(url, { headers: { Authorization: `Bearer ${token('prof_b')}` } })
  const sans = await request.post(url, { headers: { Authorization: 'Bearer invalide' } })
  const inconnue = await request.post(`${API}/sessions/999999/questions/${qs[0]}/demarrer`)
  const qinconnue = await request.post(`${API}/sessions/${idSession}/questions/999999/demarrer`)
  console.log('RP-11 B / sans jeton / session inconnue / question inconnue ->', b.status(), sans.status(), inconnue.status(), qinconnue.status())
  expect([b.status(), sans.status(), inconnue.status(), qinconnue.status()]).toEqual([403, 401, 404, 404])
})

test('RP-12 Reconnexion', async () => { test.skip(true, 'Manuel – à faire par Zeki (coupure réseau réelle)') })
test('RP-13 Latence', async () => { test.skip(true, 'Manuel – à faire par Zeki (2 smartphones, chronomètre)') })

test('RP-14 Fin de session : podium final', async ({ page, request, browser }) => {
  const { etu } = await preparer(page, request, browser, ['Alice', 'Bob'])
  for (let i = 0; i < 3; i++) {
    await demarrerQuestion(page)
    const multiple = i === 1
    for (const [n, e] of Object.values(etu).entries()) {
      if (multiple) { await e.page.getByRole('button', { name: /INSERT/ }).click(); await e.page.getByRole('button', { name: /UPDATE/ }).click(); await e.page.getByRole('button', { name: 'Valider ma réponse' }).click() }
      else await reponse(e.page, n === 0 ? 'SELECT' : 'DELETE')
    }
    await page.getByRole('button', { name: 'Clore maintenant' }).click()
    await expect(page.getByRole('region', { name: 'Résultats de la question' })).toBeVisible()
  }
  await page.getByRole('button', { name: 'Terminer le quiz' }).click()
  await expect(page.getByText('Bravo à tous !')).toBeVisible()
  await expect(etu.Alice.page.getByText('Quiz terminé')).toBeVisible()
  await cap(page, 'RP-14_podium_enseignant'); await cap(etu.Alice.page, 'RP-14_podium_etudiant')
  expect(sql(`SELECT state FROM quiz_sessions ORDER BY id DESC LIMIT 1`)[0][0]).toBe('TERMINEE')
})
