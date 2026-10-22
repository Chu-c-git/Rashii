import { useEffect, useState } from 'react';
import { getHealth } from './api/client';
import AppShell from './components/layout/AppShell';
import RentMap from './components/map/RentMap';
import EstimatePanel, { type ApiStatus } from './components/panel/EstimatePanel';

export default function App() {
  const [apiStatus, setApiStatus] = useState<ApiStatus>('checking');

  useEffect(() => {
    getHealth()
      .then(() => setApiStatus('ok'))
      .catch(() => setApiStatus('error'));
  }, []);

  return <AppShell map={<RentMap />} panel={<EstimatePanel apiStatus={apiStatus} />} />;
}
