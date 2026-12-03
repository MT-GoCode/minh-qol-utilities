import { del, get, list, put } from '@vercel/blob';

// Anyone may send questions. Only a Mac that holds BITES_KEY may read and take them.
const mine = req => req.headers.get('authorization') === `Bearer ${process.env.BITES_KEY}`;

export async function POST(req) {
  const { device, questions } = await req.json();
  const bySlug = Object.groupBy(questions, q => q.slug);
  await Promise.all(Object.entries(bySlug).map(([slug, qs]) =>
    put(`pings/${slug}/${Date.now()}.json`, JSON.stringify({ device, time: Date.now(), questions: qs }),
      { access: 'private', addRandomSuffix: true, contentType: 'application/json' })));
  return Response.json({ sent: questions.length });
}

export async function GET(req) {
  if (!mine(req)) return new Response('', { status: 401 });
  const slugs = new URL(req.url).searchParams.getAll('slug');
  const found = await Promise.all((slugs.length ? slugs.map(s => `pings/${s}/`) : ['pings/']).map(prefix => list({ prefix })));
  const pings = await Promise.all(found.flatMap(r => r.blobs).map(async b => {
    const { stream } = await get(b.pathname, { access: 'private', useCache: false });
    return { pathname: b.pathname, ...JSON.parse(await new Response(stream).text()) };
  }));
  return Response.json(pings);
}

export async function DELETE(req) {
  if (!mine(req)) return new Response('', { status: 401 });
  const { pathnames } = await req.json();
  await del(pathnames);
  return Response.json({ taken: pathnames.length });
}
