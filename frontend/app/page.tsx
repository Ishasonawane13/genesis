"use client";

import React, { useEffect, useState } from 'react';
import axios from 'axios';
import styles from './page.module.css';
import {
  Chart as ChartJS,
  CategoryScale,
  LinearScale,
  PointElement,
  LineElement,
  Title,
  Tooltip,
  Legend,
} from 'chart.js';
import { Line } from 'react-chartjs-2';

ChartJS.register(
  CategoryScale,
  LinearScale,
  PointElement,
  LineElement,
  Title,
  Tooltip,
  Legend
);

interface InventoryItem {
  name: string;
  type: 'finished' | 'raw';
  current_stock: number;
}

interface DashboardData {
  history: any[];
  predictions: number[];
}

// Client-side cache to prevent redundant API calls
const dashboardCache: Record<string, { data: any; timestamp: number }> = {};
const CACHE_TTL = 5 * 60 * 1000; // 5 minutes in ms

const Dashboard = () => {
  const [inventory, setInventory] = useState<InventoryItem[]>([]);
  const [selectedItemName, setSelectedItemName] = useState<string>('All Products');
  const [dashboardData, setDashboardData] = useState<DashboardData | null>(null);
  const [riskAlert, setRiskAlert] = useState<string | null>(null);
  const [summaryStats, setSummaryStats] = useState({ currentStock: 0, predictedDemand: 0 });
  const [isLoading, setIsLoading] = useState<boolean>(false);
  const [allProductsCache, setAllProductsCache] = useState<any>(null);

  useEffect(() => {
    fetchInventory();
  }, []);

  const fetchInventory = async () => {
    try {
      const response = await axios.get('http://127.0.0.1:8000/inventory');
      setInventory(response.data.inventory);
      if (selectedItemName === 'All Products' && response.data.inventory.length > 0) {
        const finishedGoods = response.data.inventory.filter((i: any) => i.type === 'finished');
        const totalStock = finishedGoods.reduce((sum: number, i: any) => sum + i.current_stock, 0);
        setSummaryStats(prev => ({ ...prev, currentStock: totalStock }));
      }
    } catch (error) {
      console.error('Error fetching inventory:', error);
    }
  };

  useEffect(() => {
    if (selectedItemName === 'All Products' && inventory.length > 0) {
      handleAllProductsView();
    }
  }, [inventory]);

  const handleAllProductsView = async () => {
    // Prevent duplicate calls while loading
    if (isLoading) return;
    
    setSelectedItemName('All Products');
    const finishedGoods = inventory.filter(item => item.type === 'finished');
    if (finishedGoods.length === 0) return;

    // Check client-side cache first
    if (allProductsCache) {
      const { data, timestamp } = allProductsCache;
      if (Date.now() - timestamp < CACHE_TTL) {
        // Use cached data - instant!
        setDashboardData(data.dashboardData);
        setSummaryStats(data.summaryStats);
        setRiskAlert(null);
        return;
      }
    }

    setIsLoading(true);
    try {
      const response = await axios.get(`http://127.0.0.1:8000/dashboard/all`);
      const allResults = response.data;

      let combinedPredictions = [0, 0, 0, 0, 0, 0, 0];
      let totalStock = 0;

      Object.keys(allResults).forEach(itemName => {
        const itemData = allResults[itemName];
        itemData.predictions.forEach((val: number, idx: number) => {
          combinedPredictions[idx] += val;
        });
        totalStock += itemData.current_stock;
      });

      const totalPredicted = combinedPredictions.reduce((a, b) => a + b, 0);

      const newDashboardData = { history: [], predictions: combinedPredictions };
      const newSummaryStats = { currentStock: totalStock, predictedDemand: Math.round(totalPredicted) };
      
      setDashboardData(newDashboardData);
      setSummaryStats(newSummaryStats);
      setRiskAlert(null);
      
      // Cache the result client-side
      setAllProductsCache({
        data: { dashboardData: newDashboardData, summaryStats: newSummaryStats },
        timestamp: Date.now()
      });
    } catch (e) {
      console.error("Error fetching all predictions summary:", e);
    } finally {
      setIsLoading(false);
    }
  };

  const handleItemClick = async (item: InventoryItem) => {
    // Prevent duplicate calls while loading
    if (isLoading) return;
    
    setSelectedItemName(item.name);
    
    // Check client-side cache
    const cached = dashboardCache[item.name];
    if (cached && Date.now() - cached.timestamp < CACHE_TTL) {
      setDashboardData(cached.data.dashboardData);
      setSummaryStats(cached.data.summaryStats);
      setRiskAlert(cached.data.riskAlert);
      return;
    }
    
    setIsLoading(true);
    setDashboardData(null);
    setRiskAlert(null);

    try {
      const response = await axios.get(`http://127.0.0.1:8000/dashboard?item_name=${item.name}`);
      setDashboardData(response.data);

      const totalPredictedOutflow = response.data.predictions.reduce((a: number, b: number) => a + b, 0);
      setSummaryStats({
        currentStock: item.current_stock,
        predictedDemand: Math.round(totalPredictedOutflow)
      });

      let newRiskAlert: string | null = null;
      if (item.current_stock < totalPredictedOutflow) {
        newRiskAlert = `Warning: Stock (${item.current_stock}) is below predicted 7-day demand (${Math.round(totalPredictedOutflow)})!`;
        setRiskAlert(newRiskAlert);
      }
      
      // Cache the result
      dashboardCache[item.name] = {
        data: {
          dashboardData: response.data,
          summaryStats: { currentStock: item.current_stock, predictedDemand: Math.round(totalPredictedOutflow) },
          riskAlert: newRiskAlert
        },
        timestamp: Date.now()
      };
    } catch (error) {
      console.error('Error fetching dashboard data:', error);
    } finally {
      setIsLoading(false);
    }
  };

  const handleAction = async (action: 'sell' | 'produce' | 'stock-up', itemName: string, qty: number) => {
    try {
      let endpoint = 'http://127.0.0.1:8000/';
      let body: any = { qty };
      
      if (action === 'sell') {
        endpoint += 'sell';
        body.shoe_name = itemName;
      } else if (action === 'produce') {
        endpoint += 'produce';
        body.shoe_name = itemName;
      } else {
        endpoint += 'stock-up';
        body.item_name = itemName;
      }
      
      await axios.post(endpoint, body);
      
      // Clear cache so fresh data is fetched
      delete dashboardCache[itemName];
      setAllProductsCache(null);
      
      // Refresh inventory immediately for real-time update
      const invResponse = await axios.get('http://127.0.0.1:8000/inventory');
      setInventory(invResponse.data.inventory);
      
      // Update current stock in summary stats
      const newStock = invResponse.data.inventory.find((i: any) => i.name === itemName)?.current_stock || 0;
      setSummaryStats(prev => ({ ...prev, currentStock: newStock }));
      
    } catch (error: any) {
      console.error(`Error performing ${action}:`, error);
      alert(error.response?.data?.detail || `Failed to ${action} ${itemName}`);
    }
  };

  return (
    <div className={styles.dashboard}>
      <div className={styles.sidebar}>
        <div className={styles.sidebarHeader}>
          <span className={styles.icon}>🛒</span>
          <h2>Products</h2>
        </div>

        <div className={styles.itemList}>
          {inventory.filter(item => item.type === 'finished').map(item => (
            <div
              key={item.name}
              className={`${styles.item} ${selectedItemName === item.name ? styles.active : ''}`}
              onClick={() => handleItemClick(item)}
            >
              {item.name}
            </div>
          ))}

          <div
            className={`${styles.item} ${styles.combinedItem} ${selectedItemName === 'All Products' ? styles.active : ''}`}
            onClick={handleAllProductsView}
          >
            <span className={styles.icon}>📊</span>
            All Products
          </div>
        </div>

        <div className={styles.rawMaterials}>
          <h3 className={styles.sectionTitle}>Raw Materials</h3>
          {inventory.filter(item => item.type === 'raw').map(item => (
            <div
              key={item.name}
              className={`${styles.item} ${selectedItemName === item.name ? styles.active : ''}`}
              onClick={() => handleItemClick(item)}
            >
              {item.name}
            </div>
          ))}
        </div>
      </div>

      <div className={styles.mainView}>
        <header className={styles.mainHeader}>
          <h1>Inventory AI: {selectedItemName}</h1>
        </header>
        
        {riskAlert && <div className={styles.alertBanner} style={{ marginBottom: '1rem' }}>{riskAlert}</div>}

        <section className={styles.statsGrid}>
          <div className={styles.statCard}>
            <h3>Current Stock</h3>
            <p className={styles.statValue}>{summaryStats.currentStock} units</p>
          </div>
          <div className={styles.statCard}>
            <h3>Predicted Demand (Next 7 Days)</h3>
            <p className={styles.statValue}>{summaryStats.predictedDemand} units</p>
          </div>
        </section>

        <div className={styles.chartContainer}>
          {isLoading && (
            <div className={styles.loadingOverlay}>
              <div className={styles.spinner}></div>
              <span>Updating Forecast...</span>
            </div>
          )}

          {dashboardData && (
            <div className={styles.chartSection}>
              <div className={styles.chartHeader}>
                <span className={styles.legendColor}></span>
                <span>Forecast: {selectedItemName}</span>
              </div>
              <div className={styles.chartWrapper}>
                <Line
                  options={{
                    responsive: true,
                    maintainAspectRatio: false,
                    scales: {
                      y: { beginAtZero: false, grid: { color: '#f0f0f0' } },
                      x: { grid: { display: false } }
                    },
                    plugins: {
                      legend: { display: false }
                    }
                  }}
                  data={{
                    labels: ['Today', 'Tomorrow', 'Day 3', 'Day 4', 'Day 5', 'Day 6', 'Day 7'],
                    datasets: [
                      {
                        label: 'Forecast',
                        data: dashboardData.predictions,
                        borderColor: '#3b82f6',
                        backgroundColor: 'rgba(59, 130, 246, 0.1)',
                        fill: true,
                        tension: 0.4,
                        pointRadius: 4,
                        pointBackgroundColor: '#3b82f6'
                      },
                    ],
                  }}
                />
              </div>
            </div>
          )}
        </div>

        {selectedItemName !== 'All Products' && (
          <div className={styles.actionSection}>
            <h3>Actions</h3>
            <div className={styles.actions}>
              {inventory.find(i => i.name === selectedItemName)?.type === 'finished' ? (
                <>
                  <button className={styles.btnSell} onClick={() => handleAction('sell', selectedItemName, 10)}>Sell 10</button>
                  <button className={styles.btnProduce} onClick={() => handleAction('produce', selectedItemName, 20)}>Produce 20</button>
                </>
              ) : (
                <button className={styles.btnOrder} onClick={() => handleAction('stock-up', selectedItemName, 100)}>Buy from Vendor +100</button>
              )}
            </div>
          </div>
        )}
      </div>
    </div>
  );
};

export default Dashboard;
