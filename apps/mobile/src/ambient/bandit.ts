import { MODES, type Mode, type Probabilities } from './policies.ts';

// The learned policy: a contextual bandit with linear Thompson sampling (Agrawal and Goyal 2013).
// Each Delivery mode's reward is a linear function of the features with a Gaussian prior; the
// policy draws each mode's weights from their posterior and takes the mode that scores highest, so
// it explores in proportion to its uncertainty. It learns from every settled decision, whichever
// policy made it, so it starts from what the rule policy's decisions taught it.

/** The posterior of one mode's weights: precision B = λI + Σ x xᵀ and target f = Σ r x, from which
 * the mean is B⁻¹ f and the covariance v² B⁻¹. */
type Arm = { precision: number[][]; target: number[] };

export type Bandit = { arms: Record<Mode, Arm>; observations: number };

const PRIOR_PRECISION = 1;
const NOISE = 0.5;
// Draws per decision to estimate how likely Thompson sampling is to pick each mode.
const DRAWS = 400;

export function newBandit(dimension: number): Bandit {
  const arm = (): Arm => ({
    precision: identity(dimension).map((row) => row.map((value) => value * PRIOR_PRECISION)),
    target: new Array<number>(dimension).fill(0),
  });
  return { arms: { notify: arm(), digest: arm(), widget: arm() }, observations: 0 };
}

/** The bandit after observing `reward` for `mode` with features `x`. */
export function learn(bandit: Bandit, mode: Mode, x: number[], reward: number): Bandit {
  const arm = bandit.arms[mode];
  const precision = arm.precision.map((row, i) => row.map((value, j) => value + x[i] * x[j]));
  const target = arm.target.map((value, i) => value + reward * x[i]);
  return {
    arms: { ...bandit.arms, [mode]: { precision, target } },
    observations: bandit.observations + 1,
  };
}

/** Each mode's expected reward under the posterior mean. */
export function expected(bandit: Bandit, x: number[]): Probabilities {
  const result = { notify: 0, digest: 0, widget: 0 };
  for (const mode of MODES) result[mode] = dot(mean(bandit.arms[mode]), x);
  return result;
}

/** The mode with the highest expected reward. */
export function greedy(bandit: Bandit, x: number[]): Mode {
  const scores = expected(bandit, x);
  return MODES.reduce((best, mode) => (scores[mode] > scores[best] ? mode : best));
}

/** How often Thompson sampling picks each mode for `x`, estimated over many draws, given a
 * uniform random source. */
export function thompson(bandit: Bandit, x: number[], random: () => number): Probabilities {
  const normal = gaussian(random);
  const posteriors = MODES.map((mode) => {
    const lower = cholesky(bandit.arms[mode].precision);
    return { mode, lower, center: dot(solveCholesky(lower, bandit.arms[mode].target), x) };
  });
  const wins = { notify: 0, digest: 0, widget: 0 };
  for (let draw = 0; draw < DRAWS; draw += 1) {
    let best: Mode = 'notify';
    let bestScore = -Infinity;
    for (const { mode, lower, center } of posteriors) {
      // A draw of the weights is μ + v L⁻ᵀ z with B = L Lᵀ, so its score is μᵀx + v (L⁻ᵀ z)ᵀ x.
      const z = x.map(() => normal());
      const score = center + NOISE * dot(backSubstitute(lower, z), x);
      if (score > bestScore) [best, bestScore] = [mode, score];
    }
    wins[best] += 1;
  }
  return { notify: wins.notify / DRAWS, digest: wins.digest / DRAWS, widget: wins.widget / DRAWS };
}

function mean(arm: Arm): number[] {
  return solveCholesky(cholesky(arm.precision), arm.target);
}

function identity(size: number): number[][] {
  return Array.from({ length: size }, (_, i) =>
    Array.from({ length: size }, (_, j) => (i === j ? 1 : 0))
  );
}

function dot(a: number[], b: number[]): number {
  return a.reduce((sum, value, i) => sum + value * b[i], 0);
}

/** The lower-triangular L with L Lᵀ = `matrix`, which is symmetric positive definite. */
function cholesky(matrix: number[][]): number[][] {
  const size = matrix.length;
  const lower = Array.from({ length: size }, () => new Array<number>(size).fill(0));
  for (let i = 0; i < size; i += 1) {
    for (let j = 0; j <= i; j += 1) {
      let sum = matrix[i][j];
      for (let k = 0; k < j; k += 1) sum -= lower[i][k] * lower[j][k];
      lower[i][j] = i === j ? Math.sqrt(sum) : sum / lower[j][j];
    }
  }
  return lower;
}

/** The solution of L Lᵀ v = b. */
function solveCholesky(lower: number[][], b: number[]): number[] {
  const size = b.length;
  const y = new Array<number>(size).fill(0);
  for (let i = 0; i < size; i += 1) {
    let sum = b[i];
    for (let k = 0; k < i; k += 1) sum -= lower[i][k] * y[k];
    y[i] = sum / lower[i][i];
  }
  return backSubstitute(lower, y);
}

/** The solution of Lᵀ v = y. */
function backSubstitute(lower: number[][], y: number[]): number[] {
  const size = y.length;
  const v = new Array<number>(size).fill(0);
  for (let i = size - 1; i >= 0; i -= 1) {
    let sum = y[i];
    for (let k = i + 1; k < size; k += 1) sum -= lower[k][i] * v[k];
    v[i] = sum / lower[i][i];
  }
  return v;
}

/** Standard normal draws from a uniform source (Box-Muller). */
function gaussian(random: () => number): () => number {
  return () => {
    const u = 1 - random();
    return Math.sqrt(-2 * Math.log(u)) * Math.cos(2 * Math.PI * random());
  };
}

/** A seeded uniform source (mulberry32), for reproducible tests. */
export function seeded(seed: number): () => number {
  let state = seed >>> 0;
  return () => {
    state = (state + 0x6d2b79f5) >>> 0;
    let t = state;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}
