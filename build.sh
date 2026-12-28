#!/usr/bin/env bash

set -o errexit

echo "Installing dependencies..."
pip install -r requirements.txt

echo "Collecting static files..."
python manage.py collectstatic --no-input

echo "Applying database migrations..."
python manage.py migrate

echo "Synchronizing catalog products..."
python manage.py sync_products --fail-on-error

echo "Attaching shortcut category images..."
python manage.py seed_category_images --fail-on-missing

echo "Build completed successfully!"
