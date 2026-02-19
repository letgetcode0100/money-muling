import pandas as pd
import networkx as nx
from collections import defaultdict, deque
import numpy as np
from datetime import datetime, timedelta
import uuid
import time

class MoneyMulingDetector:
    def __init__(self):
        self.transactions = None
        self.graph = None
        self.rings = {}  # Store identified rings
        self.start_time = None
        self.legitimate_accounts = set()
        self.MAX_CYCLE_LENGTH = 6  # Balanced between speed and detection
        self.MIN_CYCLE_LENGTH = 3
        self.PROCESSING_TIME_LIMIT = 12  # 12 seconds for 2K data processing

    def load_transactions(self, transactions_df):
        """Load transaction data"""
        self.transactions = transactions_df.copy()
        self.start_time = time.time()
        self._build_graph()
        self._identify_legitimate_accounts()

    def _build_graph(self):
        """Build transaction graph from data"""
        self.graph = nx.DiGraph()

        # Add nodes (accounts)
        accounts = set(self.transactions['from_account']).union(set(self.transactions['to_account']))
        self.graph.add_nodes_from(accounts)

        # Add edges (transactions) - use single weight per edge pair
        edge_data = defaultdict(lambda: {'count': 0, 'total_amount': 0, 'amounts': []})
        
        for _, row in self.transactions.iterrows():
            key = (row['from_account'], row['to_account'])
            edge_data[key]['count'] += 1
            edge_data[key]['total_amount'] += row['amount']
            edge_data[key]['amounts'].append(row['amount'])
            edge_data[key]['last_timestamp'] = row['timestamp']
        
        # Add aggregated edges to graph
        for (src, dst), data in edge_data.items():
            avg_amount = data['total_amount'] / data['count']
            self.graph.add_edge(
                src, dst,
                amount=avg_amount,
                total_amount=data['total_amount'],
                count=data['count'],
                timestamp=data['last_timestamp']
            )

    def _identify_legitimate_accounts(self):
        """Identify legitimate accounts to exclude from fraud detection"""
        from legitimate_accounts import LegitimateAccountDetector
        
        detector = LegitimateAccountDetector()
        self.legitimate_accounts, self.account_profiles = detector.identify_legitimate_accounts(
            self.transactions, self.graph
        )

    def detect_circular_fund_routing(self, max_cycle_length=None):
        """Detect circular fund routing - optimized for 2K datasets"""
        if max_cycle_length is None:
            max_cycle_length = self.MAX_CYCLE_LENGTH
        
        cycles = []
        
        try:
            if time.time() - self.start_time > self.PROCESSING_TIME_LIMIT:
                return cycles
            
            all_cycles = []
            cycle_count = 0
            
            # For small graphs (2K data), check more nodes
            node_degrees = [(n, self.graph.degree(n)) for n in self.graph.nodes()]
            sorted_nodes = sorted(node_degrees, key=lambda x: x[1], reverse=True)
            
            # For 2K data: check up to 60 nodes or 40% of high-degree nodes
            num_transactions = len(self.transactions)
            if num_transactions < 5000:  # Small dataset (like 2K)
                max_nodes = min(60, max(40, len(sorted_nodes) // 2))  # 40-60 nodes
            else:
                max_nodes = min(30, max(15, len(sorted_nodes) // 20))
            
            for node, degree in sorted_nodes[:max_nodes]:
                if time.time() - self.start_time > self.PROCESSING_TIME_LIMIT - 2:
                    break
                
                if degree < 2:  # Skip isolated nodes
                    continue
                
                try:
                    # For small datasets, can afford more neighbors
                    neighbors = list(self.graph.successors(node))[:20]
                    if len(neighbors) < 2:
                        continue
                    
                    subgraph = self.graph.subgraph(neighbors + [node])
                    node_cycles = list(nx.simple_cycles(subgraph))
                    
                    for cycle in node_cycles:
                        if self.MIN_CYCLE_LENGTH <= len(cycle) <= max_cycle_length:
                            all_cycles.append(list(cycle))
                            cycle_count += 1
                            if cycle_count >= 200:  # Higher cap for 2K data
                                break
                except:
                    continue
                    
                if cycle_count >= 200:
                    break

            seen_cycles = set()
            
            for cycle in all_cycles:
                cycle_key = tuple(sorted(cycle))
                if cycle_key in seen_cycles:
                    continue
                seen_cycles.add(cycle_key)
                
                # Skip if contains legitimate accounts
                if any(acc in self.legitimate_accounts for acc in cycle):
                    continue
                
                # Calculate cycle properties
                cycle_edges = []
                total_amount = 0
                timestamps = []

                for i in range(len(cycle)):
                    from_acc = cycle[i]
                    to_acc = cycle[(i + 1) % len(cycle)]

                    if self.graph.has_edge(from_acc, to_acc):
                        edge_data = self.graph.get_edge_data(from_acc, to_acc)
                        cycle_edges.append((from_acc, to_acc, edge_data))
                        total_amount += edge_data.get('amount', 0)
                        timestamps.append(edge_data.get('timestamp'))

                if not cycle_edges:
                    continue

                if timestamps and len(timestamps) > 1:
                    time_span = max(timestamps) - min(timestamps)
                else:
                    time_span = timedelta(0)

                # For 2K data, be less aggressive with filtering
                if total_amount > 500000:
                    continue

                ring_id = f"RING_{len(self.rings):03d}"
                self.rings[ring_id] = {
                    'type': 'circular_routing',
                    'members': cycle,
                    'edges': cycle_edges,
                    'total_amount': total_amount
                }

                cycles.append({
                    'cycle': cycle,
                    'length': len(cycle),
                    'total_amount': total_amount,
                    'time_span': time_span,
                    'edges': cycle_edges,
                    'ring_id': ring_id
                })

        except Exception as e:
            print(f"Error detecting circular routing: {e}")

        return cycles

    def detect_smurfing_patterns(self, threshold_amount=10000, min_splits=8):
        """Detect smurfing patterns - optimized for 2K datasets"""
        smurfing_groups = []

        # Early exit if processing time exceeded
        if time.time() - self.start_time > self.PROCESSING_TIME_LIMIT - 3:
            return smurfing_groups

        # Skip expensive grouping for large datasets - sample high-volume accounts
        unique_senders = self.transactions['from_account'].unique()
        
        num_transactions = len(self.transactions)
        if num_transactions < 5000:  # For 2K data, check more accounts
            # Check up to 150 senders for 2K data (higher threshold for sensitivity)
            if len(unique_senders) > 150:
                sender_volumes = self.transactions.groupby('from_account')['amount'].sum().nlargest(150)
                unique_senders = sender_volumes.index
            checked_limit = 150  # Allow checking more accounts
            confidence_threshold = 0.5  # Lower threshold for 2K data
        else:
            # For larger datasets, check top 100 senders only
            if len(unique_senders) > 500:
                sender_volumes = self.transactions.groupby('from_account')['amount'].sum().nlargest(100)
                unique_senders = sender_volumes.index
            checked_limit = 50
            confidence_threshold = 0.6
        
        checked = 0
        for source_account in unique_senders:
            if checked > checked_limit:
                break
            checked += 1
            
            # Skip legitimate accounts
            if source_account in self.legitimate_accounts:
                continue
            
            # Quick filter by volume first
            account_txs = self.transactions[self.transactions['from_account'] == source_account]
            if account_txs['amount'].sum() < threshold_amount:
                continue
            
            if len(account_txs) < min_splits:
                continue

            total_outflow = account_txs['amount'].sum()
            avg_amount = account_txs['amount'].mean()
            max_amount = account_txs['amount'].max()

            # More lenient thresholds for 2K data detection
            if num_transactions < 5000:
                # For 2K data, be less aggressive - catch more patterns
                if not (total_outflow > threshold_amount and
                        avg_amount < threshold_amount * 0.1 and
                        max_amount < threshold_amount * 0.5):
                    continue
            else:
                # For larger datasets, keep conservative thresholds
                if not (total_outflow > threshold_amount * 1.5 and
                        avg_amount < threshold_amount * 0.08 and
                        max_amount < threshold_amount * 0.4):
                    continue

            recipients = list(account_txs['to_account'].unique())
            
            # Skip if recipients are mostly legitimate
            legitimate_recipients = sum(1 for r in recipients if r in self.legitimate_accounts)
            if legitimate_recipients / len(recipients) > 0.6:
                continue

            suspicious_score = self._calculate_smurfing_score(account_txs, threshold_amount)
            
            # Apply size-specific confidence threshold
            if suspicious_score < confidence_threshold:
                continue

            ring_id = f"RING_{len(self.rings):03d}"
            
            self.rings[ring_id] = {
                'type': 'smurfing',
                'members': [source_account] + recipients,
                'source': source_account,
                'recipients': recipients,
                'total_amount': total_outflow
            }

            smurfing_groups.append({
                'source_account': source_account,
                'total_amount': total_outflow,
                'num_transactions': len(account_txs),
                'recipients': recipients,
                'avg_amount': avg_amount,
                'suspicious_score': suspicious_score,
                'ring_id': ring_id
            })

        return smurfing_groups

    def detect_layered_shell_networks(self, min_layer_depth=3):
        """Detect layered shell networks - optimized for 2K datasets"""
        shell_networks = []

        # Early exit if processing time exceeded
        if time.time() - self.start_time > self.PROCESSING_TIME_LIMIT - 2:
            return shell_networks

        try:
            # Skip expensive centrality calculation - use only degree and volume
            high_degree_accounts = [(n, self.graph.degree(n)) for n in self.graph.nodes() if self.graph.degree(n) >= 3]
            
            if len(high_degree_accounts) < 5:
                return shell_networks
            
            # For 2K data, check more accounts for detection
            num_transactions = len(self.transactions)
            if num_transactions < 5000:
                top_candidates = min(80, len(high_degree_accounts))  # Check more for 2K
            else:
                top_candidates = 40  # Conservative for large datasets
            
            # Quick volume calculation - only for top candidates
            top_accounts = sorted(high_degree_accounts, key=lambda x: x[1], reverse=True)[:top_candidates]
            account_volumes = {}
            for acc, _ in top_accounts:
                account_volumes[acc] = self.transactions[self.transactions['from_account'] == acc]['amount'].sum()

            # Find low-volume intermediaries (potential shell accounts)
            potential_shells = []
            for account, degree in top_accounts:
                if account in self.legitimate_accounts:
                    continue
                
                volume = account_volumes.get(account, 0)
                
                # Adjusted thresholds for 2K data - be more sensitive
                if num_transactions < 5000:
                    # For 2K data: shell accounts have 3-15 degree and volume < 3000
                    if degree >= 3 and degree <= 15 and volume < 3000 and volume > 0:
                        potential_shells.append(account)
                else:
                    # Conservative for large data
                    if degree >= 3 and degree <= 12 and volume < 2000 and volume > 0:
                        potential_shells.append(account)

            # Return if too few potential shells
            if len(potential_shells) < min_layer_depth:
                return shell_networks

            # Create small subgraph to find connected groups
            if potential_shells:
                try:
                    shell_subgraph = self.graph.subgraph(potential_shells)
                    # Group connected shells
                    components = list(nx.connected_components(shell_subgraph.to_undirected()))
                    
                    for component in components:
                        # For 2K data, allow slightly larger networks
                        if num_transactions < 5000:
                            max_size = 20  # Allow larger shells for 2K data
                        else:
                            max_size = 15
                        
                        if len(component) >= min_layer_depth and len(component) <= max_size:
                            ring_id = f"RING_{len(self.rings):03d}"
                            component_list = list(component)
                            
                            self.rings[ring_id] = {
                                'type': 'shell_network',
                                'members': component_list,
                                'size': len(component_list),
                                'total_volume': sum(account_volumes.get(acc, 0) for acc in component_list)
                            }

                            shell_networks.append({
                                'accounts': component_list,
                                'ring_id': ring_id,
                                'network_size': len(component_list)
                            })
                except:
                    pass

        except Exception as e:
            print(f"Error detecting shell networks: {e}")

        return shell_networks
                            'size': len(component),
        return shell_networks

    def _calculate_smurfing_score(self, transaction_group, threshold):
        """Calculate suspicious score for smurfing pattern"""
        amounts = transaction_group['amount'].values
        total = amounts.sum()

        # Score based on amount distribution uniformity
        std_dev = np.std(amounts)
        mean = np.mean(amounts)

        # Lower std/mean ratio indicates more uniform splitting (more suspicious)
        uniformity_ratio = std_dev / mean if mean > 0 else 0

        # Score based on how well amounts avoid detection thresholds
        amounts_below_threshold = sum(1 for amt in amounts if amt < threshold * 0.1)
        threshold_avoidance_score = amounts_below_threshold / len(amounts)

        return (1 - uniformity_ratio) * 0.6 + threshold_avoidance_score * 0.4

    def run_full_detection(self):
        """Run all detection algorithms"""
        results = {
            'circular_routing': self.detect_circular_fund_routing(),
            'smurfing': self.detect_smurfing_patterns(),
            'shell_networks': self.detect_layered_shell_networks(),
            'rings': self.rings
        }

        return results

    def get_all_accounts(self):
        """Get all accounts in the graph"""
        return list(self.graph.nodes())

    def get_account_transactions(self, account):
        """Get all transactions for a specific account"""
        if self.transactions is None:
            return []
        
        return self.transactions[
            (self.transactions['from_account'] == account) | 
            (self.transactions['to_account'] == account)
        ].to_dict('records')