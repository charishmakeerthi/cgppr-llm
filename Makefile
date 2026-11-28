.PHONY: demo test xlsx
demo:
	python run_demo.py
test:
	python -m unittest discover tests
xlsx:
	python planning/capacity_model.py --xlsx ../02_Calculations.xlsx
