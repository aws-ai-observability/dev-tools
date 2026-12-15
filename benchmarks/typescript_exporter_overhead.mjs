/** Run after npm run build in packages/typescript; no network or real payloads. */
import { cpus, platform, arch } from 'node:os';
import { performance } from 'node:perf_hooks';
import { createRequire } from 'node:module';
const require = createRequire(new URL('../packages/typescript/package.json', import.meta.url));
const { BasicTracerProvider, SimpleSpanProcessor, InMemorySpanExporter } = require('@opentelemetry/sdk-trace-base');
const { ReconcilingSpanExporter, VERSION } = await import('../packages/typescript/dist/index.js');
const rounds = Number(process.argv[2] ?? 200);
if (!Number.isSafeInteger(rounds) || rounds < 2) throw new Error('rounds must be an integer >= 2');
const capture = new InMemorySpanExporter();
const provider = new BasicTracerProvider({spanProcessors: [new SimpleSpanProcessor(capture)]});
const tracer = provider.getTracer('aoa.benchmark');
for (let i = 0; i < 80; i++) {
  const span = tracer.startSpan('chat', {attributes: {
    'gen_ai.operation.name': 'chat', 'gen_ai.system': 'aws.bedrock',
    'gen_ai.request.model': 'amazon.nova-lite-v1:0',
    'gen_ai.usage.input_tokens': 32, 'gen_ai.input.messages': 'synthetic prompt',
    'app.contact': 'synthetic@example.com',
  }});
  span.addEvent('gen_ai.user.message', {content: 'synthetic prompt'});
  span.end();
}
const spans = capture.getFinishedSpans();
function run(wrapped, count) {
  const single = [];
  let batchMs = 0;
  for (let r = 0; r < count; r++) {
    const memory = new InMemorySpanExporter();
    const exporter = wrapped ? new ReconcilingSpanExporter(memory) : memory;
    const check = result => { if (result.code !== 0) throw new Error('export failed'); };
    for (const span of spans) {
      const start = performance.now();
      exporter.export([span], check);
      single.push((performance.now() - start) * 1000);
    }
    const start = performance.now();
    exporter.export(spans, check);
    batchMs += performance.now() - start;
  }
  single.sort((a,b) => a-b);
  const pct = p => single[Math.ceil(single.length*p)-1];
  return {p50_us: pct(.5), p95_us: pct(.95), p99_us: pct(.99), batch_mean_us: batchMs*1000/(count*spans.length)};
}
run(true, 20);
const baseline = run(false, rounds);
const pipeline = run(true, rounds);
console.log(JSON.stringify({conditions: {node: process.version, platform: platform(), arch: arch(), cpu: cpus()[0]?.model, cpus: cpus().length, version: VERSION, rounds, spans_per_round: spans.length, workload: '80 independent synthetic model spans, one content event and email attribute each'}, results: {baseline, pipeline, added_p95_us: pipeline.p95_us-baseline.p95_us}}, null, 2));
await provider.shutdown();
