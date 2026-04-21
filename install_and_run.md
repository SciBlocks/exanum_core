 
The_big_one/                                                                                                                                                                                                                              
  ├── Philosophie.md, Architecture_palier_{1,2,3}.md, Notes_librairies.md  (specs existantes, intouchées)                                                                                                                                   
  ├── README.md, pyproject.toml, .python-version, .gitignore                                                                                                                                                                                
  ├── provenance/                    ← schéma Pydantic YAML (testé)                                                                                                                                                                         
  ├── platform-server/                                                                                                                                                                                                                      
  │   ├── backend/                   ← FastAPI : /healthz /auth/dev-token /me /chat /sessions                                                                                                                                               
  │   └── frontend/                  ← React+Vite : onglets Chat / Terminal (xterm.js)                                                                                                                                                      
  ├── agent-runner/                                                                                                                                                                                                                         
  │   ├── gateway-node/              ← Node + ws + node-pty, verify JWT mock OU Keycloak                                                                                                                                                    
  │   └── docker-ctrl/               ← FastAPI : docker run/stop, volumes, quotas, cap_drop                                                                                                                                                 
  ├── container-image/Dockerfile     ← ubuntu 24 + node + python + @anthropic-ai/claude-code                                                                                                                                                
  ├── infra/keycloak/                ← docker-compose + realm export (user devuser/devuser)                                                                                                                                                 
  └── scripts/dev.sh                 ← lance les 4 services en parallèle                                                                                                                                                                    
                                                                                                                                                                                                                                            
  Contrats d'API fixés                                                                                                                                                                                                                      
                                                                                                                                                                                                                                            
  - Frontend ↔ backend : proxy Vite /api/* → 127.0.0.1:8000. JWT Bearer partout.                                                                                                                                                            
  - Backend ↔ docker-ctrl : HTTP POST /sessions, DELETE /sessions/{id} (même machine, localhost).
  - Frontend ↔ gateway-node : WebSocket ws://127.0.0.1:9000/pty/{session_id}?token=<jwt>. Token vérifié côté gateway (mock ou JWKS Keycloak).                                                                                               
  - AUTH_MODE=mock|keycloak : la même variable d'env pilote backend et gateway, pour rester cohérents.                                                                                                                                      
  - Containers nommés : bigdft-user-<user_id>-<session_id> — partagé entre docker-ctrl (création) et gateway (docker exec).                                                                                                                 
                                                                                                                                                                                                                                            
  Contraintes sécurité déjà en place (à affiner)                                                                                                                                                                                            
                                                                                                                                                                                                                                            
  - cap_drop=["ALL"], security_opt=["no-new-privileges"], mem_limit, nano_cpus.                                                                                                                                                             
  - Volumes : /data ro, /workspace rw isolé par user, /provenance rw isolé par user, .ssh ro optionnel.
  - Pas d'exposition de docker.sock au container user.                                                                                                                                                                                      
                                                                                                                                                                                                                                            
  Démarrage                                                                                                                                                                                                                                 
                                                                                                                                                                                                                                            
  cd /home/yopla/PycharmProjects/The_big_one                
                                                                                                                                                                                                                                            
  # 1. Python workspace
  uv sync                                                                                                                                                                                                                                   
                                                            
  # 2. Node deps
  (cd platform-server/frontend && npm install)
  (cd agent-runner/gateway-node && npm install)                                                                                                                                                                                             
   
  # 3. Image container utilisateur (nécessite ANTHROPIC_API_KEY à l'usage, pas au build)                                                                                                                                                    
  ./container-image/build.sh                                
                                                                                                                                                                                                                                            
  # 4. Lancer la stack en mode mock auth                                                                                                                                                                                                    
  ./scripts/dev.sh
                                                                                                                                                                                                                                            
  # 5. Ouvrir http://localhost:5173 — l'onglet Terminal essaiera POST /sessions                                                                                                                                                             
  #    puis ouvrira la WebSocket vers le container Docker.
                                                                                                                                                                                                                                            
  Pour tester Keycloak plus tard : AUTH_MODE=keycloak ./scripts/dev.sh (après docker compose -f infra/keycloak/docker-compose.yml up).                                                                                                      
                                                                                                                                                                                                                                            
  Ce qui est stub et qu'il faudra compléter                                                                                                                                                                                                 
                                                            
  - platform_backend/chat.py renvoie du texte fixe — à brancher sur agent-slapsci.                                                                                                                                                          
  - Aucune écriture de YAML de provenance côté chat encore — le schéma est prêt, il faut appeler dump_yaml depuis le backend quand un tool ou un LLM call est fait.
  - docker-ctrl ne liste pas les sessions existantes (get/list à ajouter quand le multi-session par user arrivera).                                                                                                                         
  - Pas de TTL de container (à ajouter : un cron qui stoppe les containers inactifs > N heures).                                                                                                                                            
  - Frontend : pas de gestion d'erreur propre ni d'état "session en cours de démarrage".                                                                                                                                                    
                                                                                                                                                                                                                                            
  Point à vérifier au premier lancement                                                                                                                                                                                                     
                                                                                                                                                                                                                                            
  - Permissions Docker : docker ps doit marcher sans sudo pour l'utilisateur qui lance dev.sh.                                                                                                                                              
  - L'image bigdft-platform-user:0.1 installe @anthropic-ai/claude-code via npm : la première fois que tu tapes claude dans le terminal du container, il demandera ton token Anthropic officiel (pas slapsci). C'est le comportement voulu
  pour cette phase.                                                                                                                                                                                                                         
                                                            
  Dis-moi si tu veux que j'enchaîne sur :                                                                                                                                                                                                   
  - (A) brancher agent-slapsci dans /chat (remplacer le stub),
  - (B) ajouter le TTL + listage des sessions dans docker-ctrl,                                                                                                                                                                             
  - (C) compléter le Dockerfile avec PyBigDFT / remotemanager / une clé SSH de test,
  - (D) un premier tests/e2e qui démarre tout en CI (docker-in-docker).  
