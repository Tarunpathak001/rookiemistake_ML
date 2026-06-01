import { Router } from 'express';
import analyzeRouter from './analyze';
import projectsRouter from './projects';
import feedbackRouter from './feedback';
import snippetsRouter from './snippets';
import metricsRouter from './metrics';
import mlRouter from './ml';

const router = Router();

// Mount v1 routes
router.use('/analyze', analyzeRouter);
router.use('/projects', projectsRouter);
router.use('/feedback', feedbackRouter);
router.use('/', snippetsRouter);
router.use('/metrics', metricsRouter);
router.use('/ml', mlRouter);

export default router;
