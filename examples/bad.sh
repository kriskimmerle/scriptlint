#!/bin/bash

# A script with issues: no set -e, no help, uses sudo

echo "Deploying to production..."

# TODO: Add error handling
sudo cp -r /home/deploy/app/* /opt/myapp/
sudo rm -rf /tmp/old_deploy/

cd /opt/myapp
npm install
npm run build

echo "Deploy complete"
