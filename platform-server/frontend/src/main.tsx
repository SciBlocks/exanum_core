import React from "react";
import ReactDOM from "react-dom/client";
import { App } from "./App";
import { completeSignIn } from "./auth";
import "./index.css";

// Back from the Keycloak sign-in page: trade the code for tokens BEFORE any
// component asks for one, or each would start a sign-in of its own.
completeSignIn().finally(() => {
  ReactDOM.createRoot(document.getElementById("root")!).render(
    <React.StrictMode>
      <App />
    </React.StrictMode>,
  );
});
