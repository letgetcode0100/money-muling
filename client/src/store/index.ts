import { create } from 'zustand';
import type { AnalysisResult, GraphData } from '../types';
import Papa from 'papaparse';
import { GraphBuilder } from '../engine/graph';
import { PatternDetector } from '../engine/detectors';
import { RiskScorer } from '../engine/scoring';

interface AppState {
    isAnalyzing: boolean;
    graphData: GraphData | null;
    analysisResult: AnalysisResult | null;
    error: string | null;

    processFile: (file: File) => Promise<void>;
    reset: () => void;
}

export const useAppStore = create<AppState>((set) => ({
    isAnalyzing: false,
    graphData: null,
    analysisResult: null,
    error: null,

    reset: () => set({ isAnalyzing: false, graphData: null, analysisResult: null, error: null }),

    processFile: async (file: File) => {
        set({ isAnalyzing: true, error: null });
        const startTime = performance.now();

        try {
            // For files >250KB, use backend processing (optimized for 2K+ datasets)
            if (file.size > 250 * 1024) {
                // Use backend API for larger files (2K+ transactions)
                await processLargeFileViaBackend(file, set, startTime);
            } else {
                // Use frontend processing for small files (<250KB)
                await processSmallFileFrontend(file, set, startTime);
            }
        } catch (e: any) {
            set({ isAnalyzing: false, error: e.message });
        }
    }
}));

async function processSmallFileFrontend(file: File, set: any, startTime: number) {
    Papa.parse(file, {
        header: true,
        skipEmptyLines: true,
        complete: (results) => {
            try {
                const rawData = results.data as any[];
                if (!rawData[0].sender_id || !rawData[0].receiver_id || !rawData[0].amount) {
                    throw new Error("Invalid CSV format. Missing required columns.");
                }

                const transactions = rawData.map(row => ({
                    transaction_id: row.transaction_id || Math.random().toString(),
                    sender_id: row.sender_id,
                    receiver_id: row.receiver_id,
                    amount: parseFloat(row.amount),
                    timestamp: row.timestamp || new Date().toISOString()
                }));

                // 1. Build Graph
                const builder = new GraphBuilder(transactions);
                const graphData = builder.build();
                const adjacency = builder.getAdjacencyList();

                // 2. Detect Patterns
                const detector = new PatternDetector(graphData, adjacency);
                const rings = detector.detectAll();

                // 3. Score Risk
                const suspiciousAccounts = RiskScorer.calculateScores(graphData.nodes, rings);

                const endTime = performance.now();
                const processingTime = (endTime - startTime) / 1000;

                const analysisResult: AnalysisResult = {
                    suspicious_accounts: suspiciousAccounts,
                    fraud_rings: rings,
                    summary: {
                        total_accounts_analyzed: graphData.nodes.length,
                        suspicious_accounts_flagged: suspiciousAccounts.length,
                        fraud_rings_detected: rings.length,
                        processing_time_seconds: processingTime
                    },
                    graphData: graphData
                };

                set({
                    isAnalyzing: false,
                    graphData,
                    analysisResult
                });

            } catch (err: any) {
                set({ isAnalyzing: false, error: err.message || "Failed to process data" });
            }
        },
        error: (err) => {
            set({ isAnalyzing: false, error: "CSV Parsing Error: " + err.message });
        }
    });
}

async function processLargeFileViaBackend(file: File, set: any, startTime: number) {
    try {
        const formData = new FormData();
        formData.append('file', file);

        // Upload file
        const uploadRes = await fetch('http://localhost:5000/api/upload-transactions', {
            method: 'POST',
            body: formData
        });

        if (!uploadRes.ok) {
            const error = await uploadRes.json();
            throw new Error(error.error || 'Upload failed');
        }

        // Run detection
        const detectionRes = await fetch('http://localhost:5000/api/run-detection', {
            method: 'POST'
        });

        if (!detectionRes.ok) {
            const error = await detectionRes.json();
            throw new Error(error.error || 'Detection failed');
        }

        const detectionData = await detectionRes.json();
        const fraudRingOutput = detectionData.fraud_ring_output;

        const endTime = performance.now();
        const processingTime = (endTime - startTime) / 1000;

        // Convert backend format to frontend format
        const analysisResult: AnalysisResult = {
            suspicious_accounts: fraudRingOutput.suspicious_accounts,
            fraud_rings: fraudRingOutput.fraud_rings,
            summary: {
                total_accounts_analyzed: fraudRingOutput.summary.total_accounts_analyzed,
                suspicious_accounts_flagged: fraudRingOutput.summary.suspicious_accounts_flagged,
                fraud_rings_detected: fraudRingOutput.summary.fraud_rings_detected,
                processing_time_seconds: processingTime
            },
            graphData: {
                nodes: fraudRingOutput.suspicious_accounts.map((acc: any) => ({
                    id: acc.account_id,
                    isSuspicious: true,
                    riskScore: acc.suspicion_score
                })),
                links: []
            }
        };

        set({
            isAnalyzing: false,
            analysisResult
        });

    } catch (err: any) {
        set({ isAnalyzing: false, error: err.message || "Backend processing failed" });
    }
}
