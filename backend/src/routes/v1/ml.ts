import { Router, Request, Response, NextFunction } from 'express';
import { spawn } from 'child_process';
import path from 'path';
import config from '../../config';
import { logger } from '../../lib/logger';
import { z } from 'zod';
import type { Certainty, Severity, Scope } from '../../types';

const router = Router();

const mlAnalyzeSchema = z.object({
  code: z.string().min(1, 'Code is required').max(config.api.maxCodeSize, 'Code size exceeds limit'),
  language: z.enum(['javascript', 'typescript', 'python']),
});

const severityWeights: Record<Severity, number> = {
  error: 2.5,
  warning: 1.35,
  info: 0.6,
};

const certaintyWeights: Record<Certainty, number> = {
  definite: 1,
  possible: 0.84,
  heuristic: 0.68,
};

function clampScore(score: number): number {
  return Math.min(10, Math.max(0, Number(score.toFixed(1))));
}

function countLines(code: string): number {
  return code.split(/\r?\n/).length;
}

function getMLSeverity(name: string): Severity {
  switch (name) {
    case 'missing_await':
    case 'off_by_one_loop':
    case 'hardcoded_secret':
    case 'dangerous_eval':
    case 'dangerous_shell_exec':
    case 'sql_string_interpolation':
    case 'unbalanced_structure':
      return 'error';
    case 'var_usage':
    case 'console_log_left':
    case 'array_mutation':
      return 'info';
    default:
      return 'warning';
  }
}

function getMLCertainty(confidence: number): Certainty {
  if (confidence >= 0.85) {
    return 'definite';
  }

  if (confidence >= 0.6) {
    return 'possible';
  }

  return 'heuristic';
}

function getMLScope(name: string): Scope {
  switch (name) {
    case 'no_error_handling':
    case 'missing_default_switch':
    case 'unbalanced_structure':
      return 'module';
    case 'array_mutation':
      return 'function';
    default:
      return 'local';
  }
}

function scoreMLFindings(
  findings: Array<{ severity: Severity; certainty: Certainty; confidence: number }>,
  code: string
): number {
  const weightedPenalty = findings.reduce((total, finding) => {
    const confidenceFactor = 0.75 + finding.confidence * 0.5;
    return total + severityWeights[finding.severity] * certaintyWeights[finding.certainty] * confidenceFactor;
  }, 0);

  const densityPenalty = weightedPenalty / Math.max(1, Math.sqrt(countLines(code)));
  return clampScore(10 - densityPenalty);
}

/**
 * Runs a Python ML command with optional stdin pipe and returns the stdout JSON response
 */
function runPythonCommand(args: string[], stdinInput?: string): Promise<any> {
  return new Promise((resolve, reject) => {
    const pythonScript = path.resolve(__dirname, '../../ml/engine.py');
    const child = spawn('python', [pythonScript, ...args]);
    
    let stdoutData = '';
    let stderrData = '';

    if (stdinInput && child.stdin) {
      child.stdin.write(stdinInput);
      child.stdin.end();
    }

    child.stdout.on('data', (data) => {
      stdoutData += data.toString();
    });

    child.stderr.on('data', (data) => {
      stderrData += data.toString();
    });

    child.on('close', (code) => {
      if (code !== 0) {
        logger.error('Python ML execution failed', { code, stderr: stderrData });
        reject(new Error(`Python process exited with code ${code}: ${stderrData}`));
        return;
      }
      try {
        const parsed = JSON.parse(stdoutData.trim());
        resolve(parsed);
      } catch (err) {
        logger.error('Failed to parse Python JSON output', { stdout: stdoutData, error: err });
        reject(new Error('Invalid response from ML engine'));
      }
    });

    child.on('error', (err) => {
      logger.error('Failed to start Python process', { error: err });
      reject(err);
    });
  });
}

/**
 * @swagger
 * /api/v1/ml/analyze:
 *   post:
 *     summary: Analyze code for mistakes using ML model (AST-free)
 *     tags: [Machine Learning]
 *     requestBody:
 *       required: true
 *       content:
 *         application/json:
 *           schema:
 *             type: object
 *             required:
 *               - code
 *               - language
 *             properties:
 *               code:
 *                 type: string
 *               language:
 *                 type: string
 *                 enum: [javascript, typescript, python]
 *     responses:
 *       200:
 *         description: Prediction results and corrected code
 */
router.post('/analyze', async (req: Request, res: Response, next: NextFunction): Promise<void> => {
  try {
    const { code, language } = mlAnalyzeSchema.parse(req.body);
    logger.info('Running ML AST-free code analysis', { language });

    const result = await runPythonCommand(['predict', `--lang=${language}`, '--stdin'], code);
    
    if (result.status === 'error') {
      res.status(400).json({ error: result.message });
      return;
    }

    // Format ML predictions into standard mistake schema similar to AST results
    const mistakes = (result.predictions || []).map((pred: any, index: number) => {
      const severity = getMLSeverity(pred.name);
      const certainty = getMLCertainty(pred.confidence);
      const scope = getMLScope(pred.name);
      let message = `Suspected issue: ${pred.name} (detected by ML model)`;
      let fix = `Review line ${pred.line} to fix ${pred.name}.`;

      // Assign context descriptions to ML findings
      if (pred.name === 'double_equals') {
        message = 'Using loose equality == instead of === (ML detection)';
        fix = 'Change to === or !== for strict comparisons.';
      } else if (pred.name === 'var_usage') {
        message = 'Using var keyword which has function scope (ML detection)';
        fix = 'Replace var with let or const.';
      } else if (pred.name === 'console_log_left') {
        message = 'Console log statement left in code (ML detection)';
        fix = 'Remove console statement or wrap in development condition.';
      } else if (pred.name === 'missing_await') {
        message = 'Async function called without await (ML detection)';
        fix = 'Prepend await to the function call.';
      } else if (pred.name === 'empty_catch') {
        message = 'Empty catch or except block (ML detection)';
        fix = 'Add error logging or rethrow the exception.';
      } else if (pred.name === 'off_by_one_loop') {
        message = 'Loop boundary may run one step too far (ML detection)';
        fix = 'Use a strict upper bound so the loop stops before the final invalid index.';
      } else if (pred.name === 'no_error_handling') {
        message = 'Async or IO work appears to run without local error handling (ML detection)';
        fix = 'Wrap the risky operation in try/catch or add an explicit error path.';
      } else if (pred.name === 'nullable_access') {
        message = 'Property chain may dereference a nullable value (ML detection)';
        fix = 'Guard the object before access or use optional chaining/null checks.';
      } else if (pred.name === 'hardcoded_secret') {
        message = 'Hardcoded secret-like value detected in source (ML detection)';
        fix = 'Move the secret to environment/config storage and reference it indirectly.';
      } else if (pred.name === 'unbalanced_structure') {
        message = 'Code structure is incomplete or has missing closing delimiters (ML repair)';
        fix = 'Add the missing closing delimiter(s) so the block or expression is syntactically complete.';
      }

      return {
        id: 1000 + index,
        name: pred.name,
        line: pred.line,
        column: 1, // AST-free line level model
        severity,
        certainty,
        confidence: pred.confidence,
        scope,
        message,
        ast_facts: {
          ml_confidence: pred.confidence,
          ml_engine: 'ast_free_logreg_lexical_v3',
          ...(pred.details || {}),
        },
        explanation:
          pred.name === 'unbalanced_structure'
            ? `The AST-free repair pass detected unclosed delimiters and appended the missing closing tokens. Reported confidence: ${Math.round(pred.confidence * 100)}%.`
            : `This finding was produced by an AST-free logistic regression pipeline that uses lexical signals, surrounding-line context, and learned code patterns. Reported confidence: ${Math.round(pred.confidence * 100)}%.`,
        fix,
      };
    });

    const score = scoreMLFindings(mistakes, code);

    res.json({
      mistakes,
      score,
      fixedCode: result.corrected_code,
    });
  } catch (error) {
    next(error);
  }
});

/**
 * @swagger
 * /api/v1/ml/train:
 *   post:
 *     summary: Trigger training of the ML model on SQLite data
 *     tags: [Machine Learning]
 *     responses:
 *       200:
 *         description: Training statistics
 */
router.post('/train', async (req: Request, res: Response, next: NextFunction): Promise<void> => {
  try {
    logger.info('Triggering ML model training on database samples');
    const result = await runPythonCommand(['train', `--db=${config.dbPath}`]);
    
    if (result.status === 'error') {
      res.status(500).json({ error: result.message });
      return;
    }
    
    res.json(result);
  } catch (error) {
    next(error);
  }
});

/**
 * @swagger
 * /api/v1/ml/status:
 *   get:
 *     summary: Get status and metrics of the ML model
 *     tags: [Machine Learning]
 *     responses:
 *       200:
 *         description: Current model configuration and training state
 */
router.get('/status', async (req: Request, res: Response, next: NextFunction): Promise<void> => {
  try {
    const result = await runPythonCommand(['status']);
    res.json(result);
  } catch (error) {
    next(error);
  }
});

export default router;
