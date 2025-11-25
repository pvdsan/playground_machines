#!/bin/bash
# Emotion Machine Development Environment Starter

set -e

# Colors for output
GREEN='\033[0;32m'
BLUE='\033[0;34m'
YELLOW='\033[1;33m'
RED='\033[0;31m'
NC='\033[0m' # No Color

PROJECT_DIR="/Users/mugdhagangal/emotion-machine"
BACKEND_PID_FILE="$PROJECT_DIR/.backend.pid"
FRONTEND_PID_FILE="$PROJECT_DIR/.frontend.pid"

echo "🚀 Starting Emotion Machine Development Environment..."
echo ""

# Set up PATH for PostgreSQL
export PATH="/opt/homebrew/opt/postgresql@17/bin:$PATH"

# Check if PostgreSQL is running
echo -e "${BLUE}Checking PostgreSQL...${NC}"
if brew services list | grep -q "postgresql@17.*started"; then
    echo -e "${GREEN}✅ PostgreSQL is running${NC}"
else
    echo -e "${YELLOW}⚠️  Starting PostgreSQL...${NC}"
    brew services start postgresql@17
    sleep 2
fi

# Check database connection
if psql -d emotion_machine -c "SELECT 1;" > /dev/null 2>&1; then
    echo -e "${GREEN}✅ Database connection OK${NC}"
else
    echo -e "${RED}❌ Database connection failed${NC}"
    exit 1
fi

echo ""
echo -e "${BLUE}Starting Backend Server...${NC}"

# Start backend server
cd "$PROJECT_DIR/server"
export PATH="$HOME/.local/bin:$PATH"
export PATH="/opt/homebrew/opt/postgresql@17/bin:$PATH"

# Kill old backend if running
if [ -f "$BACKEND_PID_FILE" ]; then
    OLD_PID=$(cat "$BACKEND_PID_FILE")
    if ps -p "$OLD_PID" > /dev/null 2>&1; then
        echo -e "${YELLOW}Stopping old backend server (PID: $OLD_PID)...${NC}"
        kill "$OLD_PID" 2>/dev/null || true
        sleep 2
    fi
fi

# Start new backend
nohup uv run uvicorn app.main:app --reload --host 0.0.0.0 --port 8100 > "$PROJECT_DIR/backend.log" 2>&1 &
BACKEND_PID=$!
echo $BACKEND_PID > "$BACKEND_PID_FILE"
echo -e "${GREEN}✅ Backend server started (PID: $BACKEND_PID)${NC}"

# Wait for backend to start
echo -e "${BLUE}Waiting for backend to initialize...${NC}"
sleep 5

# Check if backend is responding
if curl -s http://localhost:8100/healthz > /dev/null 2>&1; then
    echo -e "${GREEN}✅ Backend is responding!${NC}"
else
    echo -e "${YELLOW}⚠️  Backend may still be starting up...${NC}"
fi

echo ""
echo -e "${BLUE}Starting Frontend Server...${NC}"

# Start frontend server
cd "$PROJECT_DIR/web"

# Kill old frontend if running
if [ -f "$FRONTEND_PID_FILE" ]; then
    OLD_PID=$(cat "$FRONTEND_PID_FILE")
    if ps -p "$OLD_PID" > /dev/null 2>&1; then
        echo -e "${YELLOW}Stopping old frontend server (PID: $OLD_PID)...${NC}"
        kill "$OLD_PID" 2>/dev/null || true
        sleep 2
    fi
fi

# Start new frontend
nohup npm run dev > "$PROJECT_DIR/frontend.log" 2>&1 &
FRONTEND_PID=$!
echo $FRONTEND_PID > "$FRONTEND_PID_FILE"
echo -e "${GREEN}✅ Frontend server started (PID: $FRONTEND_PID)${NC}"

echo ""
echo -e "${GREEN}═══════════════════════════════════════════════════════${NC}"
echo -e "${GREEN}  ✨ Emotion Machine is running!${NC}"
echo -e "${GREEN}═══════════════════════════════════════════════════════${NC}"
echo ""
echo -e "${BLUE}Access your app:${NC}"
echo "  🌐 Frontend: http://localhost:3000"
echo "  📡 Backend API: http://localhost:8100/docs"
echo "  ❤️  Health Check: http://localhost:8100/healthz"
echo ""
echo -e "${BLUE}View logs:${NC}"
echo "  Backend:  tail -f $PROJECT_DIR/backend.log"
echo "  Frontend: tail -f $PROJECT_DIR/frontend.log"
echo ""
echo -e "${BLUE}Stop servers:${NC}"
echo "  Run: $PROJECT_DIR/stop-dev.sh"
echo ""

