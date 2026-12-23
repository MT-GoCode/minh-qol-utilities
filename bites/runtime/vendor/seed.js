// Imported first, because the libraries keep the Math.random they find. Seeded, so a bite draws the same every time.
import { randomLcg } from 'd3';

let next = Math.random;  // for the libraries that draw a number while they load
Math.random = () => next();
Math.random.seed = n => { next = randomLcg(n); };
