import { test, expect, type Page } from '@playwright/test'
import { API, cap, captureSurEchec, creerCours, creerQuiz, agirComme, sql, QCM, lancerSeance } from '../lib/api'
import { etudiant, demarrerSeance, demarrerQuestion, reculerChrono, pointsDe, cloreQuestion } from '../lib/live'

captureSurEchec(test)
// Cahier QM-24 : Q1 de A = QCM simple, QCM multiple, QCM (relier non jouable ici), 20 s.
let c: number, q1: number, qs: number[]
const bareme = (id: number) => `/quiz/${id}/bareme`
const getB = async (request: any, id: number) => (await request.get(`${API}/quiz/${id}/bareme`)).json()
const putB = (request: any, id: number, body: object) => request.put(`${API}/quiz/${id}/bareme`, { data: body })
const enregistrer = (page: Page) => page.getByRole('button', { name: 'Enregistrer le barème' }).click()
const champ = (page: Page, i: number) => page.getByLabel('Points', { exact: true }).nth(i)
test.beforeEach(async ({ request }) => {
  c = await creerCours(request, `C-${Math.random().toString(36).slice(2, 6)}`, 6)
  const a = await creerQuiz(request, c, 'Q1', 2)
  q1 = a.idQuiz; qs = a.questions.map((q) => q.idQuestion)
})

test('RB-01 Barème par défaut', async ({ page }) => {
  await page.goto(bareme(q1))
  await expect(page.getByRole('radio', { name: /Quiz noté/ })).toBeChecked()
  await expect(page.getByLabel('Bonus activé')).toBeChecked()
  for (let i = 0; i < 3; i++) await expect(champ(page, i)).toHaveValue('1000')
  await expect(page.getByText('Total : 3000 pts')).toBeVisible()
  await cap(page, 'RB-01_defaut')
})

test('RB-02 Modifier les points', async ({ page, request }) => {
  await page.goto(bareme(q1))
  for (const [i, v] of ['1000', '500', '2000'].entries()) await champ(page, i).fill(v)
  await enregistrer(page)
  await expect(page.getByText('Barème et type du quiz enregistrés.')).toBeVisible()
  await expect(page.getByText('Total : 3500 pts')).toBeVisible()
  await page.reload()
  await expect(champ(page, 1)).toHaveValue('500'); await expect(champ(page, 2)).toHaveValue('2000')
  expect((await getB(request, q1)).pointsMax).toBe(3500)
})

test('RB-03 Bornes acceptées (0 puis 2000)', async ({ page, request }) => {
  await page.goto(bareme(q1))
  await champ(page, 0).fill('0'); await enregistrer(page)
  await expect(page.getByText('Barème et type du quiz enregistrés.')).toBeVisible()
  await expect(page.getByText('Non notée').first()).toBeVisible()
  await cap(page, 'RB-03_zero')
  await champ(page, 0).fill('2000'); await enregistrer(page)
  await expect(page.getByText('Total : 4000 pts')).toBeVisible()
  expect((await getB(request, q1)).questions[0].points).toBe(2000)
})

test('RB-04 Valeurs refusées (-5, 2001, 12,5)', async ({ page, request }) => {
  await page.goto(bareme(q1))
  for (const v of ['-5', '2001', '12.5']) {
    await champ(page, 0).fill(v); await enregistrer(page)
    await expect(page.getByRole('alert').first()).toBeVisible()
    await cap(page, `RB-04_${v}`)
    expect((await getB(request, q1)).questions[0].points).toBe(1000)
  }
  // type « EXAMEN » : l'UI ne propose que Noté / Sondage ; on vérifie les choix offerts.
  expect(await page.getByRole('radio').count()).toBe(2)
  const r = await putB(request, q1, { type: 'EXAMEN', bonusActif: true, questions: qs.map((id) => ({ idQuestion: id, points: 1000 })) })
  expect(r.status()).toBe(400)
})

test('RB-05 Question d\'un autre quiz (non atteignable par l\'UI)', async () => {
  test.skip(true, 'L\'écran n\'envoie que les questions du quiz ouvert : le scénario ne peut pas être joué depuis le navigateur (couvert par pytest).')
})

test('RB-06 Passer en Sondage', async ({ page, request }) => {
  await page.goto(bareme(q1))
  await page.getByRole('radio', { name: /Sondage/ }).check()
  await enregistrer(page)
  await expect(page.getByText('Barème et type du quiz enregistrés.')).toBeVisible()
  await expect(page.getByText('Mode Sondage actif')).toBeVisible()
  await expect(page.getByLabel('Bonus activé')).toHaveCount(0)
  await expect(page.getByLabel('Points', { exact: true })).toHaveCount(0)
  await cap(page, 'RB-06_sondage')
  const q = await (await request.get(`${API}/quiz/${q1}`)).json()
  expect(q.questions[0].configuration.options.some((o: any) => o.correcte)).toBe(true)
})

async function quizSondageSansBonne(request: any) {
  const libre = (n: number) => ({ type: 'LIBRE', enonce: `Avis ${n} ?`, duree: 20, configuration: { reponsesAcceptees: [], sensibleCasse: false, note: false } })
  const a = await creerQuiz(request, c, 'Sondage', 3, [libre(1), libre(2)])
  const b = await getB(request, a.idQuiz)
  const r = await putB(request, a.idQuiz, { type: 'SONDAGE', bonusActif: false, questions: b.questions.map((q: any) => ({ idQuestion: q.idQuestion, points: 0 })) })
  expect(r.status(), await r.text()).toBe(200)
  return a
}

test('RB-07 Sondage vers Noté sans bonne réponse', async ({ page, request }) => {
  const s = await quizSondageSansBonne(request)
  await page.goto(bareme(s.idQuiz))
  await page.getByRole('radio', { name: /Quiz noté/ }).check()
  await enregistrer(page)
  await expect(page.getByText('Sans bonne réponse')).toHaveCount(2)
  await cap(page, 'RB-07_422')
  expect((await getB(request, s.idQuiz)).type).toBe('SONDAGE')
})

test('RB-08 Correction après 422', async ({ page, request }) => {
  const s = await quizSondageSansBonne(request)
  await page.goto(bareme(s.idQuiz))
  await page.getByRole('radio', { name: /Quiz noté/ }).check()
  await enregistrer(page)
  await expect(page.getByText('Sans bonne réponse')).toHaveCount(2)
  // correction : on ajoute des bonnes réponses (API, l'écran d'édition est une autre story)
  const q = await (await request.get(`${API}/quiz/${s.idQuiz}`)).json()
  const corps = { titre: q.titre, dureeDefaut: q.dureeDefaut, questions: q.questions.map((x: any) => ({ idQuestion: x.idQuestion, type: 'LIBRE', enonce: x.enonce, duree: x.duree, configuration: { reponsesAcceptees: ['ok'], sensibleCasse: false, note: true } })) }
  const m = await request.put(`${API}/quiz/${s.idQuiz}`, { data: corps }); expect(m.status(), await m.text()).toBe(200)
  await page.reload()
  await page.getByRole('radio', { name: /Quiz noté/ }).check()
  await enregistrer(page)
  await expect(page.getByText('Barème et type du quiz enregistrés.')).toBeVisible()
  expect((await getB(request, s.idQuiz)).type).toBe('NOTE')
})

test('RB-09 Séance en cours', async ({ page, request }) => {
  await lancerSeance(request, c, 3) // Q1 après la page 2 : position 3 du plan
  await page.goto(bareme(q1))
  await champ(page, 0).fill('1500'); await enregistrer(page)
  await expect(page.getByText('Impossible d’enregistrer le barème')).toBeVisible()
  await cap(page, 'RB-09_en_seance')
  expect((await getB(request, q1)).questions[0].points).toBe(1000)
})

/** Séance de Q1 démarrée, avec les étudiants demandés ; renvoie leurs connexions. */
async function seance(request: any, pseudos: string[]) {
  const s = await lancerSeance(request, c, 3, pseudos)
  await demarrerSeance(request, s.idSession)
  await demarrerQuestion(request, s.idSession, qs[0])
  const ws: Record<string, Awaited<ReturnType<typeof etudiant>>> = {}
  for (const p of pseudos) ws[p] = await etudiant(s.idSession, s.participants[p].jeton)
  return { ...s, ws }
}

test('RB-10 Barème figé après une séance jouée', async ({ page, request }) => {
  const s = await seance(request, ['Alice'])
  expect(await s.ws.Alice.repondre(qs[0], ['a'])).toBe('reponse:accuseReception')
  await cloreQuestion(request, s.idSession, qs[0])
  const avant = pointsDe(s.participants.Alice.id)
  s.ws.Alice.close()
  await request.post(`${API}/cours/${c}/presentation/terminer`) // fin de séance (API)
  await page.goto(bareme(q1))
  await champ(page, 0).fill('2000'); await enregistrer(page)
  await expect(page.getByText('Barème et type du quiz enregistrés.')).toBeVisible()
  expect(pointsDe(s.participants.Alice.id)).toEqual(avant)
  const res = await (await request.get(`${API}/sessions/${s.idSession}/questions/${qs[0]}/resultats`)).json()
  console.log('RB-10 points avant:', avant, 'résultats:', JSON.stringify(res).slice(0, 200))
})

async function pointsAt(request: any, pseudo: string, secondes: number) {
  const s = await seance(request, [pseudo])
  reculerChrono(s.idSession, secondes)
  await s.ws[pseudo].repondre(qs[0], ['a'])
  s.ws[pseudo].close()
  const p = pointsDe(s.participants[pseudo].id)[0]
  await request.post(`${API}/cours/${c}/presentation/terminer`)
  return p
}

test('RB-11 Calcul avec bonus (1000 pts, 20 s : 0 s, 10 s, 20 s)', async ({ request }) => {
  const obtenus: number[] = []
  for (const [i, t] of [0.2, 10, 19.8].entries()) { c = await creerCours(request, `C-rb11-${i}-${Math.random().toString(36).slice(2, 5)}`, 6); const a = await creerQuiz(request, c, 'Q1', 2); q1 = a.idQuiz; qs = a.questions.map((q) => q.idQuestion); obtenus.push(await pointsAt(request, 'Alice', t)) }
  console.log('RB-11 points obtenus (attendu ≈ 1000, 750, 500):', obtenus.join(', '))
  expect(Math.abs(obtenus[0] - 1000)).toBeLessThanOrEqual(15)
  expect(Math.abs(obtenus[1] - 750)).toBeLessThanOrEqual(15)
  expect(Math.abs(obtenus[2] - 500)).toBeLessThanOrEqual(15)
})

test('RB-12 Calcul sans bonus (bonus désactivé, bonne réponse à 15 s = 1000)', async ({ request, page }) => {
  const b = await getB(request, q1)
  const r = await putB(request, q1, { type: 'NOTE', bonusActif: false, questions: b.questions.map((q: any) => ({ idQuestion: q.idQuestion, points: 1000 })) })
  expect(r.status()).toBe(200)
  const p = await pointsAt(request, 'Alice', 15)
  console.log('RB-12 points obtenus (attendu 1000):', p)
  await page.goto(bareme(q1)) // capture : barème configuré sans bonus
  expect(p).toBe(1000)
})

test('RB-13 Exactitude (QCM multiple partiel = 0 ; relier / libre non jouables)', async ({ request }) => {
  const s = await seance(request, ['Alice', 'Bob'])
  await cloreQuestion(request, s.idSession, qs[0])
  await demarrerQuestion(request, s.idSession, qs[1])
  expect(await s.ws.Alice.repondre(qs[1], ['a'])).toBe('reponse:accuseReception') // multiple : 1 bonne option sur 2
  expect(await s.ws.Bob.repondre(qs[1], ['a', 'b'])).toBe('reponse:accuseReception') // toutes les bonnes
  const [a, b] = [pointsDe(s.participants.Alice.id), pointsDe(s.participants.Bob.id)]
  console.log('RB-13 partiel:', a, 'complet:', b)
  expect(a).toEqual([0]); expect(b[0]).toBeGreaterThan(0)
})

test('RB-14 Sondage en séance (aucun point, aucune bonne réponse affichée)', async ({ request, page }) => {
  const b = await getB(request, q1)
  const r = await putB(request, q1, { type: 'SONDAGE', bonusActif: false, questions: b.questions.map((q: any) => ({ idQuestion: q.idQuestion, points: 0 })) })
  expect(r.status()).toBe(200)
  const s = await seance(request, ['Alice'])
  await s.ws.Alice.repondre(qs[0], ['a'])
  await cloreQuestion(request, s.idSession, qs[0])
  const fin = await s.ws.Alice.attendre('question:fin')
  await page.goto(bareme(q1)) // capture : quiz configuré en Sondage
  console.log('RB-14 question:fin', JSON.stringify(fin.donnees), 'points:', pointsDe(s.participants.Alice.id))
  expect(pointsDe(s.participants.Alice.id)[0] ?? 0).toBe(0)
  expect(JSON.stringify(fin.donnees)).not.toMatch(/correct/i)
})

test('RB-15 Droits', async ({ page, request }) => {
  await agirComme(page, 'prof_b')
  await page.goto(bareme(q1))
  await expect(page.getByText('Barème indisponible')).toBeVisible()
  await cap(page, 'RB-15_B')
  await page.goto(bareme(9999))
  await expect(page.getByText('Barème indisponible')).toBeVisible()
  await agirComme(page, 'enseignantA', -60)
  await page.goto(bareme(q1))
  await page.waitForLoadState('networkidle')
  await cap(page, 'RB-15_sans_jeton')
  console.log('RB-15 sans jeton url:', page.url(), '|', (await page.locator('body').innerText()).slice(0, 160).replace(/\n/g, ' '))
  expect((await getB(request, q1)).questions[0].points).toBe(1000)
})
