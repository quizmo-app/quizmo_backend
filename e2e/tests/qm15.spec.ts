import { test, expect, type Page, type APIRequestContext } from '@playwright/test'
import { API, cap, captureSurEchec, creerCours, creerQuiz, agirComme, sql, QCM, lancerSeance } from '../lib/api'
import { etudiant, demarrerSeance, demarrerQuestion, cloreQuestion, questionSuivante, pointsDe } from '../lib/live'
import { execFileSync } from 'node:child_process'

captureSurEchec(test)
// Cahier QM-15 : C1 avec Q1 (QCM simple, QCM multiple, QCM simple) après la page 2 ; Q0 vide ; 2 étudiants.
let c: number, q1: number, qs: number[]
const uid = () => Math.random().toString(36).slice(2, 6)
test.beforeEach(async ({ request }) => {
  c = await creerCours(request, `C-${uid()}`, 6)
  const a = await creerQuiz(request, c, 'Q1', 2)
  q1 = a.idQuiz; qs = a.questions.map((q) => q.idQuestion)
})
/** Place la présentation sur la diapo du quiz (position 3 = après les pages 1 et 2) puis ouvre le mode présentation. */
async function surDiapoQuiz(page: Page, request: APIRequestContext, cours = c, position = 3) {
  await request.get(`${API}/cours/${cours}/presentation`)
  await request.put(`${API}/cours/${cours}/presentation/position`, { data: { position } })
  await page.goto(`/cours/${cours}/presenter`)
  await expect(page.getByRole('button', { name: 'Lancer le quiz' })).toBeVisible()
}
/** Clique « Lancer le quiz ». Renvoie true si la salle d'attente (code/QR) s'affiche ; sinon la séance existe côté serveur mais l'écran est cassé (KO RL-01). */
const lancer = async (page: Page) => {
  await page.getByRole('button', { name: 'Lancer le quiz' }).click()
  return page.getByText('CODE DE LA SÉANCE').waitFor({ timeout: 4000 }).then(() => true, () => false)
}
/** Quand l'écran est bloqué, le test se rabat sur l'API (le comportement serveur) et se signale NT dans le rapport. */
const bloque = (ecran: boolean) => { if (!ecran) test.info().annotations.push({ type: 'NT', description: 'écran salle d\'attente non affiché (voir RL-01) : comportement serveur vérifié par API' }) }
const ouvertes = (id: number) => sql(`SELECT state FROM quiz_sessions WHERE id=${id}`)[0][0]
const suivante = (request: APIRequestContext, id: number) => request.post(`${API}/sessions/${id}/question-suivante`)
const codeAffiche = async (page: Page) => (await page.locator('p.typo-code-lg').first().innerText()).trim()
const idSession = () => sql(`SELECT id FROM quiz_sessions ORDER BY id DESC LIMIT 1`)[0][0] as number
const participant = (id: number, pseudo: string) => JSON.parse(execFileSync('uv', ['run', 'python', 'e2e/seed.py', 'participant', process.env.QUIZMO_DB!, String(id), pseudo], { cwd: new URL('../..', import.meta.url).pathname }).toString()) as { id: number; jeton: string }

test('RL-01 Lancer : code, QR et lien', async ({ page, request, context }) => {
  await context.grantPermissions(['clipboard-read', 'clipboard-write'])
  await surDiapoQuiz(page, request)
  const ecran = await lancer(page)
  await cap(page, 'RL-01_apres_lancement')
  const s = sql(`SELECT code, state FROM quiz_sessions ORDER BY id DESC LIMIT 1`)[0]
  console.log('RL-01 serveur:', JSON.stringify(s), '| écran affiche la salle d\'attente:', ecran, '| texte:', (await page.locator('body').innerText()).replace(/\n+/g, ' | ').slice(0, 120))
  expect(ecran, `La séance est créée côté serveur (code ${s[0]}, état ${s[1]}) mais l'écran n'affiche pas code/QR/lien`).toBe(true)
  expect(await codeAffiche(page)).toMatch(/^[A-Z0-9]{6}$/)
  await expect(page.getByRole('img', { name: /QR code pour rejoindre/ })).toBeVisible()
  await page.getByRole('button', { name: 'Copier le lien' }).click()
  const lien = await page.evaluate(() => navigator.clipboard.readText())
  expect(lien).toContain(await codeAffiche(page))
})

test('RL-02 Codes uniques', async ({ request }) => {
  const s1 = await lancerSeance(request, c, 3)
  const c2 = await creerCours(request, `C-${uid()}`, 6); await creerQuiz(request, c2, 'Q-autre', 2)
  const s2 = await lancerSeance(request, c2, 3)
  console.log('RL-02 codes:', s1.code, s2.code)
  expect(s1.code).toMatch(/^[A-Z0-9]{6}$/); expect(s2.code).not.toBe(s1.code)
})

test('RL-03 Démarrer : première question partout', async ({ page, request }) => {
  await surDiapoQuiz(page, request)
  const ecran = await lancer(page); bloque(ecran)
  const id = idSession()
  const wa = await etudiant(id, participant(id, 'Alice').jeton), wb = await etudiant(id, participant(id, 'Bob').jeton)
  if (ecran) { await expect(page.getByText('2 participants connectés')).toBeVisible({ timeout: 10_000 }); await page.getByRole('button', { name: 'Démarrer le quiz' }).click(); await expect(page.getByRole('button', { name: /Question suivante/ })).toBeVisible() }
  else { expect((await request.post(`${API}/sessions/${id}/demarrer`)).status()).toBe(200); await suivante(request, id) }
  await cap(page, 'RL-03_apres_demarrage')
  const da = await wa.attendre('question:debut'), db = await wb.attendre('question:debut')
  expect(da.donnees.idQuestion).toBe(qs[0]); expect(db.donnees.idQuestion).toBe(qs[0])
  expect(da.donnees.tempsRestant).toBeGreaterThan(0)
})

test('RL-04 Aucun participant', async ({ page, request }) => {
  await surDiapoQuiz(page, request)
  const ecran = await lancer(page); bloque(ecran)
  if (ecran) { await page.getByRole('button', { name: 'Démarrer le quiz' }).click(); await expect(page.getByRole('alert')).toBeVisible(); console.log('RL-04 message:', await page.getByRole('alert').innerText()) }
  else { const r = await request.post(`${API}/sessions/${idSession()}/demarrer`); console.log('RL-04 API ->', r.status(), await r.text()); expect(r.status()).toBe(409) }
  await cap(page, 'RL-04_aucun_participant')
  expect(ouvertes(idSession())).toBe('SALLE_ATTENTE')
})

test('RL-05 Quiz vide (Q0)', async ({ page, request }) => {
  const c0 = await creerCours(request, `C0-${uid()}`, 6)
  const q0 = await creerQuiz(request, c0, 'Q0', 2, [QCM()])
  sql(`DELETE FROM questions WHERE quiz_id=${q0.idQuiz}`) // préparation : quiz sans question
  await surDiapoQuiz(page, request, c0)
  await page.getByRole('button', { name: 'Lancer le quiz' }).click()
  await expect(page.getByRole('alert')).toBeVisible()
  console.log('RL-05 message:', await page.getByRole('alert').innerText())
  await cap(page, 'RL-05_quiz_vide')
  expect(sql(`SELECT COUNT(*) FROM quiz_sessions WHERE quiz_id=${q0.idQuiz}`)[0][0]).toBe(0)
  const r = await request.post(`${API}/cours/${c0}/presentation/quiz/cloturer`); void r
})

test('RL-06 Lancement depuis une page de cours (pas un quiz)', async ({ page, request }) => {
  await request.get(`${API}/cours/${c}/presentation`)
  await page.goto(`/cours/${c}/presenter`)
  await page.waitForLoadState('networkidle')
  await expect(page.getByRole('button', { name: 'Lancer le quiz' })).toHaveCount(0)
  const r = await request.post(`${API}/cours/${c}/presentation/quiz/lancer`)
  expect(r.status()).toBe(409)
  await cap(page, 'RL-06_page_de_cours')
})

test('RL-07 Droits', async ({ page, request }) => {
  await request.get(`${API}/cours/${c}/presentation`)
  await agirComme(page, 'prof_b')
  await page.goto(`/cours/${c}/presenter`)
  await page.waitForLoadState('networkidle')
  await expect(page.getByRole('button', { name: 'Lancer le quiz' })).toHaveCount(0)
  await cap(page, 'RL-07_B')
  await agirComme(page, 'enseignantA', -60)
  await page.goto(`/cours/${c}/presenter`)
  await expect(page).toHaveURL(/\/connexion/)
  await cap(page, 'RL-07_sans_jeton')
  expect((await request.post(`${API}/sessions/999999/annuler`)).status()).toBe(404)
})

test('RL-08 Annuler en salle d\'attente', async ({ page, request }) => {
  await surDiapoQuiz(page, request)
  const ecran = await lancer(page); bloque(ecran)
  const id = idSession()
  const w = await etudiant(id, participant(id, 'Alice').jeton)
  if (ecran) { await page.getByRole('button', { name: 'Annuler', exact: true }).click(); await expect(page.getByRole('button', { name: 'Lancer le quiz' })).toBeVisible() }
  else expect((await request.post(`${API}/sessions/${id}/annuler`)).status()).toBe(200)
  await cap(page, 'RL-08_annule')
  expect(ouvertes(id)).toBe('ANNULEE')
  await new Promise((r) => setTimeout(r, 800))
  console.log('RL-08 évènements reçus par l\'étudiant:', w.events.map((e) => e.type).join(','))
  expect(w.events.length).toBeGreaterThan(0)
})

test('RL-09 Quiz déjà lancé : même session', async ({ page, request }) => {
  await surDiapoQuiz(page, request)
  const ecran = await lancer(page); bloque(ecran)
  const id = idSession()
  const code = sql(`SELECT code FROM quiz_sessions WHERE id=${id}`)[0][0]
  const r = await request.post(`${API}/cours/${c}/presentation/quiz/lancer`)
  expect(r.status()).toBe(200)
  expect((await r.json()).session.code).toBe(code)
  expect(sql(`SELECT COUNT(*) FROM quiz_sessions WHERE quiz_id=${q1}`)[0][0]).toBe(1)
  if (ecran) { await page.reload(); await expect(page.getByText(code as string)).toBeVisible() }
  await cap(page, 'RL-09_relance')
})

test('RL-10 Quiz déjà joué : nouvelle session, résultats conservés', async ({ request }) => {
  const s = await lancerSeance(request, c, 3, ['Alice'])
  await demarrerSeance(request, s.idSession)
  await suivante(request, s.idSession)
  const w = await etudiant(s.idSession, s.participants.Alice.jeton)
  expect(await w.repondre(qs[0], ['a'])).toBe('reponse:accuseReception')
  for (let i = 0; i < 3; i++) await suivante(request, s.idSession)
  expect(ouvertes(s.idSession)).toBe('TERMINEE')
  await request.post(`${API}/cours/${c}/presentation/quiz/cloturer`)
  await request.post(`${API}/cours/${c}/presentation/terminer`)
  await request.get(`${API}/cours/${c}/presentation`); await request.put(`${API}/cours/${c}/presentation/position`, { data: { position: 3 } })
  const r = await request.post(`${API}/cours/${c}/presentation/quiz/lancer`)
  const b = await r.json()
  console.log('RL-10 codes:', s.code, '->', b.session.code)
  expect(b.session.idSession).not.toBe(s.idSession); expect(b.session.code).not.toBe(s.code)
  expect(sql(`SELECT COUNT(*) FROM reponses WHERE participant_id=${s.participants.Alice.id}`)[0][0]).toBeGreaterThan(0)
})

test('RL-11 Arrivée en retard (aucune route « rejoindre » : NT)', async ({ request }) => {
  const s = await lancerSeance(request, c, 3, ['Alice'])
  await demarrerSeance(request, s.idSession); await suivante(request, s.idSession); await suivante(request, s.idSession)
  const retard = participant(s.idSession, 'Retardataire') // inscrit en base : le back n'a pas de route pour rejoindre
  const w = await etudiant(s.idSession, retard.jeton)
  const r2 = await w.repondre(qs[1], ['a', 'b'])
  console.log('RL-11 un étudiant arrivé pendant la question 2 répond à la question 2 ->', r2)
  test.info().annotations.push({ type: 'NT', description: `Pas de route/écran pour rejoindre une séance : règle « il joue à partir de la question 3 » non testable. Observation : un participant ajouté pendant la question 2 peut y répondre (${r2}).` })
})

test('RL-12 Coupure réseau', async () => { test.skip(true, 'Manuel – à faire par Zeki') })

test('RL-13 Calcul des points', async ({ request }) => {
  const s = await lancerSeance(request, c, 3, ['Alice', 'Bob', 'Carl'])
  await demarrerSeance(request, s.idSession); await suivante(request, s.idSession)
  const w: Record<string, Awaited<ReturnType<typeof etudiant>>> = {}
  for (const p of ['Alice', 'Bob', 'Carl']) w[p] = await etudiant(s.idSession, s.participants[p].jeton)
  await w.Alice.repondre(qs[0], ['a'])
  await new Promise((r) => setTimeout(r, 3000))
  await w.Bob.repondre(qs[0], ['a'])
  await w.Carl.repondre(qs[0], ['b'])
  await suivante(request, s.idSession)
  await w.Alice.repondre(qs[1], ['a', 'b'])
  await w.Bob.repondre(qs[1], ['a'])
  const p = (n: string) => pointsDe(s.participants[n].id)
  console.log('RL-13', JSON.stringify({ Alice: p('Alice'), Bob: p('Bob'), Carl: p('Carl') }))
  expect(p('Alice')[0]).toBeGreaterThanOrEqual(500); expect(p('Alice')[0]).toBeLessThanOrEqual(1000)
  expect(p('Alice')[0]).toBeGreaterThan(p('Bob')[0]); expect(p('Carl')[0]).toBe(0)
  expect(p('Alice')[1]).toBeGreaterThanOrEqual(500); expect(p('Bob')[1]).toBe(0)
})

test('RL-14 Fin du quiz : classement final (égalité = même rang)', async ({ page, request }) => {
  await surDiapoQuiz(page, request)
  const ecran = await lancer(page); bloque(ecran)
  const id = idSession()
  const pa = participant(id, 'Alice'), pb = participant(id, 'Bob'), pc = participant(id, 'Carl')
  const wa = await etudiant(id, pa.jeton), wb = await etudiant(id, pb.jeton), wc = await etudiant(id, pc.jeton)
  if (ecran) { await expect(page.getByText('3 participants connectés')).toBeVisible({ timeout: 10_000 }); await page.getByRole('button', { name: 'Démarrer le quiz' }).click() }
  else await demarrerSeance(request, id)
  let final: any
  for (let i = 0; i < 3; i++) {
    if (ecran) { if (i > 0) await page.getByRole('button', { name: 'Question suivante' }).click() } else await suivante(request, id)
    await wa.repondre(qs[i], i === 1 ? ['a', 'b'] : ['a']); await wb.repondre(qs[i], i === 1 ? ['a', 'b'] : ['a']); await wc.repondre(qs[i], i === 1 ? ['c'] : ['b'])
    sql(`UPDATE reponses SET points = 800 WHERE participant_id IN (${pa.id}, ${pb.id}) AND points > 0`) // égalité Alice/Bob
  }
  if (ecran) { await page.getByRole('button', { name: 'Terminer le quiz' }).click(); await expect(page.getByRole('button', { name: 'Clôturer le quiz' })).toBeVisible() }
  else final = await (await suivante(request, id)).json()
  await cap(page, 'RL-14_classement_final')
  const cl = final?.classement ?? (await (await request.get(`${API}/sessions/${id}`)).json()).classement
  console.log('RL-14 classement:', JSON.stringify(cl))
  expect(cl.map((l: any) => [l.rang, l.pseudo, l.score])).toEqual([[1, 'Alice', 2400], [1, 'Bob', 2400], [3, 'Carl', 0]])
})
