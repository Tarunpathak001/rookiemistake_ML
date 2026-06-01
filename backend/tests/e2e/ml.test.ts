import request from 'supertest';
import app, { initializeApp } from '../../src/index';

describe('ML API Routes', () => {
  beforeAll(async () => {
    await initializeApp();
  }, 30000);

  it('analyzes a realistic JavaScript snippet without defaulting to a clean 10/10 score', async () => {
    const response = await request(app)
      .post('/api/v1/ml/analyze')
      .send({
        code: `async function fetchUser(id) {
  const response = fetch('/api/users/' + id);
  const data = response.json();
  return data;
}

function processItems(items) {
  for (var i = 0; i <= items.length; i++) {
    console.log(items[i]);
    if (items[i] == null) {
      continue;
    }
  }
}

try {
  riskyOperation();
} catch (e) {
  // TODO: handle error
}
`,
        language: 'javascript',
      })
      .expect(200);

    expect(response.body.mistakes.length).toBeGreaterThanOrEqual(5);
    expect(response.body.score).toBeLessThan(10);
    expect(response.body.fixedCode).toContain("await fetch('/api/users/' + id);");
    expect(response.body.fixedCode).toContain('for (let i = 0; i < items.length; i++) {');
    expect(response.body.fixedCode).toContain('// console.log(items[i]);');
    expect(response.body.fixedCode).toContain('if (items[i] === null) {');
    expect(response.body.fixedCode).toContain('console.error(e);');

    const mistakeNames = response.body.mistakes.map((mistake: { name: string }) => mistake.name);
    expect(mistakeNames).toContain('missing_await');
    expect(mistakeNames).toContain('var_usage');
    expect(mistakeNames).toContain('off_by_one_loop');
    expect(mistakeNames).toContain('console_log_left');
    expect(mistakeNames).toContain('double_equals');
    expect(mistakeNames).toContain('empty_catch');

    const scopes = response.body.mistakes.map((mistake: { scope: string }) => mistake.scope);
    expect(scopes).not.toContain('line');
  }, 60000);

  it('trains the ML model and reports trained status', async () => {
    const trainResponse = await request(app)
      .post('/api/v1/ml/train')
      .send({})
      .expect(200);

    expect(trainResponse.body).toHaveProperty('status', 'success');
    expect(trainResponse.body.stats.samples_count).toBeGreaterThan(0);
    expect(trainResponse.body.stats.model_version).toBeGreaterThanOrEqual(1);

    const statusResponse = await request(app)
      .get('/api/v1/ml/status')
      .expect(200);

    expect(statusResponse.body).toHaveProperty('trained', true);
    expect(statusResponse.body.stats.samples_count).toBeGreaterThan(0);
  }, 60000);

  it('repairs missing closing braces even when the issue is structural rather than pattern-based', async () => {
    const response = await request(app)
      .post('/api/v1/ml/analyze')
      .send({
        code: `async function runTask() {
  if (ready) {
    console.log('running');
`,
        language: 'javascript',
      })
      .expect(200);

    expect(response.body.score).toBeLessThan(10);
    expect(response.body.fixedCode.trimEnd()).toBe(`async function runTask() {
  if (ready) {
    // console.log('running');
  }
}`.trimEnd());

    const unbalancedFinding = response.body.mistakes.find(
      (mistake: { name: string }) => mistake.name === 'unbalanced_structure'
    );

    expect(unbalancedFinding).toBeDefined();
    expect(unbalancedFinding.severity).toBe('error');
    expect(unbalancedFinding.ast_facts.missing_closers).toEqual(['}', '}']);
  }, 60000);

  it('repairs missing colons in python block starting statements', async () => {
    const response = await request(app)
      .post('/api/v1/ml/analyze')
      .send({
        code: `def process_items(items):
    for i in range(len(items)):
         print(items[i])
         
    value = None
    result = value.strip()
    
def risky_operation()
    try
        do_something()
    except Exception as error:
        print('Exception occurred')`,
        language: 'python',
      })
      .expect(200);

    expect(response.body.fixedCode).toContain('def risky_operation():');
    expect(response.body.fixedCode).toContain('    try:');
    
    const unbalancedFinding = response.body.mistakes.find(
      (mistake: { name: string }) => mistake.name === 'unbalanced_structure'
    );
    expect(unbalancedFinding).toBeDefined();
    expect(unbalancedFinding.ast_facts.missing_closers).toContain(':');
  }, 60000);

  it('repairs missing parentheses in JS/TS control flow and missing indentation in Python blocks', async () => {
    // JS/TS missing parentheses
    const jsResponse = await request(app)
      .post('/api/v1/ml/analyze')
      .send({
        code: `if x === 1 {
  console.log(x);
}`,
        language: 'javascript',
      })
      .expect(200);

    expect(jsResponse.body.fixedCode).toContain('if (x === 1) {');

    // JS/TS unbalanced parentheses on line
    const jsUnbalancedResponse = await request(app)
      .post('/api/v1/ml/analyze')
      .send({
        code: `function processItems(items) {
  for (let i = 0; i < items.length; i++
    if (items[i] === null) {
      continue;
    }
  )}
}`,
        language: 'javascript',
      })
      .expect(200);

    expect(jsUnbalancedResponse.body.fixedCode).toContain('for (let i = 0; i < items.length; i++)');

    // Python missing indentation
    const pyResponse = await request(app)
      .post('/api/v1/ml/analyze')
      .send({
        code: `def my_func():
print("inside")`,
        language: 'python',
      })
      .expect(200);

    expect(pyResponse.body.fixedCode).toContain(`def my_func():
    print("inside")`);

    // Python typo block endings (=, ;, +, -, etc.)
    const pyTypoResponse = await request(app)
      .post('/api/v1/ml/analyze')
      .send({
        code: `def add()=
print("inside")
if condition;
print("inside if")
def multiply()=:
print("multiply")
while True;:
print("loop")
def subtract()+:
print("subtract")
class MyClass-:
print("class")`,
        language: 'python',
      })
      .expect(200);

    expect(pyTypoResponse.body.fixedCode).toContain('def add():');
    expect(pyTypoResponse.body.fixedCode).toContain('if condition:');
    expect(pyTypoResponse.body.fixedCode).toContain('def multiply():');
    expect(pyTypoResponse.body.fixedCode).toContain('while True:');
    expect(pyTypoResponse.body.fixedCode).toContain('def subtract():');
    expect(pyTypoResponse.body.fixedCode).toContain('class MyClass:');
  }, 60000);
});
