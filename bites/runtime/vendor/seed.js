// Imported first, because d3 keeps the Math.random it finds. Seeded, so a bite draws the same in both modes.
let next = Math.random;  // for the libraries that draw a number while they load
Math.random = () => next();
Math.random.seed = n => { next = window.d3.randomLcg(n); };
