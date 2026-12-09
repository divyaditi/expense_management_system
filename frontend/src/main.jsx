import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import 'bootstrap/dist/css/bootstrap.min.css';
import './styles.css';
import App from './App.jsx';
import { readBrowserRoute } from './routes.js';

const initialRoute = readBrowserRoute();
createRoot(document.getElementById('root')).render(
  <StrictMode>
    <App initialRoute={initialRoute} />
  </StrictMode>,
);
