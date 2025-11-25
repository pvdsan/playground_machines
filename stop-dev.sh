#!/bin/bash
# Stop Emotion Machine Development Servers

# Colors for output
GREEN='\033[0;32m'
BLUE='\033[0;34m'
YELLOW='\033[1;33m'
RED='\033[0;31m'
NC='\033[0m' # No Color

PROJECT_DIR="/Users/mugdhagangal/emotion-machine"
BACKEND_PID_FILE="$PROJECT_DIR/.backend.pid"
FRONTEND_PID_FILE="$PROJECT_DIR/.frontend.pid"

echo -e "${BLUE}Stopping Emotion Machine servers...${NC}"
echo ""

# Stop backend
if [ -f "$BACKEND_PID_FILE" ]; then
    BACKEND_PID=$(cat "$BACKEND_PID_FILE")
    if ps -p "$BACKEND_PID" > /dev/null 2>&1; then
        echo -e "${YELLOW}Stopping backend server (PID: $BACKEND_PID)...${NC}"
        kill "$BACKEND_PID"
        sleep 2
        if ps -p "$BACKEND_PID" > /dev/null 2>&1; then
            echo -e "${YELLOW}Force killing backend...${NC}"
            kill -9 "$BACKEND_PID"
        fi
        echo -e "${GREEN}✅ Backend stopped${NC}"
    else
        echo -e "${YELLOW}Backend not running${NC}"
    fi
    rm -f "$BACKEND_PID_FILE"
else
    echo -e "${YELLOW}No backend PID file found${NC}"
fi

# Stop frontend
if [ -f "$FRONTEND_PID_FILE" ]; then
    FRONTEND_PID=$(cat "$FRONTEND_PID_FILE")
    if ps -p "$FRONTEND_PID" > /dev/null 2>&1; then
        echo -e "${YELLOW}Stopping frontend server (PID: $FRONTEND_PID)...${NC}"
        kill "$FRONTEND_PID"
        sleep 2
        if ps -p "$FRONTEND_PID" > /dev/null 2>&1; then
            echo -e "${YELLOW}Force killing frontend...${NC}"
            kill -9 "$FRONTEND_PID"
        fi
        echo -e "${GREEN}✅ Frontend stopped${NC}"
    else
        echo -e "${YELLOW}Frontend not running${NC}"
    fi
    rm -f "$FRONTEND_PID_FILE"
else
    echo -e "${YELLOW}No frontend PID file found${NC}"
fi

# Also check for any lingering processes on the ports
echo ""
echo -e "${BLUE}Checking for processes on ports...${NC}"

# Check port 8100 (backend)
if lsof -ti:8100 > /dev/null 2>&1; then
    echo -e "${YELLOW}Found process on port 8100, killing...${NC}"
    lsof -ti:8100 | xargs kill -9 2>/dev/null || true
fi

# Check port 3000 (frontend)
if lsof -ti:3000 > /dev/null 2>&1; then
    echo -e "${YELLOW}Found process on port 3000, killing...${NC}"
    lsof -ti:3000 | xargs kill -9 2>/dev/null || true
fi

echo ""
echo -e "${GREEN}✅ All servers stopped!${NC}"

