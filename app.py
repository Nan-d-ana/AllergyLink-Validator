import os
import re
from datetime import date
from flask import Flask, request, jsonify, render_template
import pymysql
from queue import Queue, Empty

app = Flask(__name__)

# Central Database Configuration
DB_CONFIG = {
    "host": "localhost",
    "user": "root",
    "password": "Root12345",
    "database": "allergy",
    "cursorclass": pymysql.cursors.DictCursor
}

class SimpleConnectionPool:
    def __init__(self, size, db_config):
        self.pool = Queue(maxsize=size)
        self.db_config = db_config

    def get_connection(self):
        try:
            conn = self.pool.get_nowait()
            conn.ping()
            return conn
        except Empty:
            return pymysql.connect(**self.db_config)

    def release_connection(self, conn):
        try:
            self.pool.put_nowait(conn)
        except:
            conn.close()

db_pool = SimpleConnectionPool(size=10, db_config=DB_CONFIG)


@app.route("/")
def home():
    """Serves the master integrated hospital portal gateway."""
    return render_template("index.html")


@app.route("/api/appointments/today", methods=["GET"])
def get_today_queue():
    """REAL-TIME FEATURE: Fetches live patient records that are strictly still 'Scheduled'."""
    today_date = date.today().strftime('%Y-%m-%d')
    connection = None
    try:
        connection = db_pool.get_connection()
        with connection.cursor() as cursor:
            sql = """
                SELECT a.appointment_id, a.token_number, a.status, p.patient_id, p.name AS patient_name, 
                       p.age, p.gender, p.is_pregnant,
                       p.reported_drug_allergies, p.food_allergies
                FROM appointments a
                INNER JOIN patients p ON a.patient_id = p.patient_id
                WHERE a.booking_date = %s AND a.status = 'Scheduled'
                ORDER BY a.token_number ASC;
            """
            cursor.execute(sql, (today_date,))
            queue = cursor.fetchall()
            
            for row in queue:
                display_allergies = []
                if row['reported_drug_allergies']:
                    display_allergies.append(f"Drugs: {row['reported_drug_allergies']}")
                if row['food_allergies']:
                    display_allergies.append(f"Food: {row['food_allergies']}")
                row['allergens'] = " | ".join(display_allergies) if display_allergies else "None Disclosed"
                
            return jsonify(queue)
    except Exception as e:
        return jsonify({"error": str(e)}), 500
    finally:
        if connection:
            db_pool.release_connection(connection)


@app.route("/api/patient/book", methods=["POST"])
def book_patient_appointment():
    """UPSTREAM INTAKE FEATURE: Patient Intake Interface."""
    data = request.get_json()
    name = data.get("name")
    age = int(data.get("age", 30))
    gender = data.get("gender", "Male")
    is_pregnant = bool(data.get("is_pregnant", False)) if gender == "Female" else False
    reported_drug_allergies = data.get("reported_drug_allergies", "").strip()
    food_allergies = data.get("food_allergies", "").strip()

    today_date = date.today().strftime('%Y-%m-%d')
    connection = None
    try:
        connection = db_pool.get_connection()
        with connection.cursor() as cursor:
            sql = """
                INSERT INTO patients (name, age, gender, is_pregnant, reported_drug_allergies, food_allergies) 
                VALUES (%s, %s, %s, %s, %s, %s);
            """
            cursor.execute(sql, (name, age, gender, is_pregnant, 
                                 reported_drug_allergies if reported_drug_allergies else None, 
                                 food_allergies if food_allergies else None))
            patient_id = cursor.lastrowid

            cursor.execute("SELECT COUNT(*) AS total FROM appointments WHERE booking_date = %s;", (today_date,))
            count_result = cursor.fetchone()
            next_token = 101 + count_result['total']

            cursor.execute(
                "INSERT INTO appointments (patient_id, token_number, booking_date, status) VALUES (%s, %s, %s, 'Scheduled');",
                (patient_id, next_token, today_date)
            )
            
            connection.commit()
            return jsonify({"success": True, "token_number": next_token})
    except Exception as e:
        if connection: connection.rollback()
        return jsonify({"error": str(e)}), 500
    finally:
        if connection:
            db_pool.release_connection(connection)


@app.route("/api/patient/prescription", methods=["GET"])
def get_patient_prescription_history():
    """
    NEW FEATURE: Fetches the committed prescription details back to the patient portal
    using their active token number session.
    """
    token_number = request.args.get("token")
    if not token_number:
        return jsonify({"error": "Missing token session parameter"}), 400

    connection = None
    try:
        connection = db_pool.get_connection()
        with connection.cursor() as cursor:
            # First look up the appointment status and mapping data identifiers
            sql_check = """
                SELECT a.status, a.patient_id, p.name FROM appointments a
                INNER JOIN patients p ON a.patient_id = p.patient_id
                WHERE a.token_number = %s AND a.booking_date = %s;
            """
            cursor.execute(sql_check, (token_number, date.today().strftime('%Y-%m-%d')))
            appt = cursor.fetchone()
            
            if not appt:
                return jsonify({"status": "NotFound"})
                
            if appt['status'] == 'Scheduled':
                return jsonify({"status": "Scheduled", "name": appt['name']})
                
            # If the status is 'Completed', pull down the committed drugs from the ledger
            sql_meds = """
                SELECT m.brand_name, log.validation_status, log.override_reason, log.timestamp
                FROM prescription_audit_logs log
                INNER JOIN medications m ON log.medication_id = m.medication_id
                WHERE log.patient_id = %s
                ORDER BY log.timestamp DESC;
            """
            cursor.execute(sql_meds, (appt['patient_id'],))
            medications = cursor.fetchall()
            
            return jsonify({
                "status": "Completed",
                "name": appt['name'],
                "medications": medications
            })
    except Exception as e:
        return jsonify({"error": str(e)}), 500
    finally:
        if connection:
            db_pool.release_connection(connection)


@app.route("/api/validate", methods=["POST"])
def validate_prescription():
    """CORE CROSS-SCREENING VALIDATION ENGINE"""
    data = request.get_json()
    patient_id = data.get("patient_id")
    medication_ids = data.get("medication_ids", [])
    
    if not medication_ids:
        return jsonify({"is_safe": True, "summary": "No medications selected.", "alerts": [], "substitutions": []})

    connection = None
    try:
        connection = db_pool.get_connection()
        with connection.cursor() as cursor:
            alerts = []
            blocked_med_ids = set()
            
            cursor.execute("SELECT name, age, gender, is_pregnant, reported_drug_allergies, food_allergies FROM patients WHERE patient_id = %s;", (patient_id,))
            patient = cursor.fetchone()
            
            if not patient:
                return jsonify({"error": "Patient context missing"}), 404

            for med_id in medication_ids:
                cursor.execute("SELECT brand_name FROM medications WHERE medication_id = %s;", (med_id,))
                current_med = cursor.fetchone()
                
                cursor.execute("""
                    SELECT i.ingredient_name, i.associated_class_id, ac.class_name, mi.ingredient_type
                    FROM medication_ingredients mi
                    INNER JOIN ingredients i ON mi.ingredient_id = i.ingredient_id
                    LEFT JOIN allergen_classes ac ON i.associated_class_id = ac.class_id
                    WHERE mi.medication_id = %s;
                """, (med_id,))
                med_ingredients = cursor.fetchall()

                if patient['reported_drug_allergies']:
                    reported_drugs = re.split(r'[,\s]+', patient['reported_drug_allergies'].lower())
                    for drug_token in reported_drugs:
                        if len(drug_token) > 2 and drug_token in current_med['brand_name'].lower():
                            alerts.append({
                                "status": "CRITICAL TABLET MATCH",
                                "offending_agent": current_med['brand_name'],
                                "triggered_allergy_class": "Direct Brand Contradiction",
                                "rationale": f"Patient reported a history of allergy to medicine matching: '{drug_token}'."
                            })
                            blocked_med_ids.add(med_id)

                if patient['food_allergies']:
                    reported_foods = re.split(r'[,\s]+', patient['food_allergies'].lower())
                    for ing in med_ingredients:
                        for food in reported_foods:
                            if len(food) > 2 and (food in ing['ingredient_name'].lower() or (ing['class_name'] and food in ing['class_name'].lower())):
                                alerts.append({
                                    "status": "CRITICAL INGREDIENT CONFLICT",
                                    "offending_agent": current_med['brand_name'],
                                    "triggered_allergy_class": f"Food-Drug Matrix Cross-Reaction ({food.capitalize()})",
                                    "rationale": f"Prescribed medicine contains variant component '{ing['ingredient_name']}', which conflicts with patient's food allergies."
                                })
                                blocked_med_ids.add(med_id)

                if patient['is_pregnant'] and med_id == 4:
                    alerts.append({
                        "status": "CRITICAL CONTRAINDICATION",
                        "offending_agent": "Erythrocin",
                        "triggered_allergy_class": "Pregnancy Category X",
                        "rationale": "Patient is female and currently pregnant. This chemical compound introduces fetal development risks."
                    })
                    blocked_med_ids.add(med_id)

            substitutions = []
            if blocked_med_ids:
                for b_id in blocked_med_ids:
                    sub_query = """
                        SELECT DISTINCT m.medication_id, m.brand_name, i.therapeutic_class
                        FROM medications m
                        INNER JOIN medication_ingredients mi ON m.medication_id = mi.medication_id
                        INNER JOIN ingredients i ON mi.ingredient_id = i.ingredient_id
                        WHERE i.therapeutic_class = (
                            SELECT DISTINCT i2.therapeutic_class FROM medication_ingredients mi2 
                            INNER JOIN ingredients i2 ON mi2.ingredient_id = i2.ingredient_id 
                            WHERE mi2.medication_id = %s AND mi2.ingredient_type = 'Active' LIMIT 1
                        ) AND m.medication_id != %s;
                    """
                    cursor.execute(sub_query, (b_id, b_id))
                    alternatives = cursor.fetchall()
                    
                    safe_alternatives = []
                    for alt in alternatives:
                        is_alt_safe = True
                        if patient['reported_drug_allergies'] and patient['reported_drug_allergies'].lower() in alt['brand_name'].lower():
                            is_alt_safe = False
                        if is_alt_safe:
                            safe_alternatives.append(alt)
                            
                    if safe_alternatives:
                        substitutions.append({
                            "blocked_medication_id": b_id,
                            "alternatives": safe_alternatives
                        })

            is_safe = len(alerts) == 0
            return jsonify({
                "is_safe": is_safe,
                "summary": "Prescription cleared." if is_safe else "Prescription blocked due to safety conflicts.",
                "alerts": alerts,
                "substitutions": substitutions
            })
    except Exception as e:
        return jsonify({"error": str(e)}), 500
    finally:
        if connection:
            db_pool.release_connection(connection)


@app.route("/api/finalize", methods=["POST"])
def finalize_prescription():
    """Saves audit trial logs AND sets appointment status to 'Completed'."""
    data = request.get_json()
    patient_id = data.get("patient_id")
    medication_ids = data.get("medication_ids", [])
    override_reason = data.get("override_reason", None)
    status = data.get("status")

    connection = None
    try:
        connection = db_pool.get_connection()
        with connection.cursor() as cursor:
            for m_id in medication_ids:
                cursor.execute(
                    "INSERT INTO prescription_audit_logs (patient_id, medication_id, validation_status, override_reason) VALUES (%s, %s, %s, %s);", 
                    (patient_id, m_id, status, override_reason)
                )
            
            cursor.execute(
                "UPDATE appointments SET status = 'Completed' WHERE patient_id = %s AND booking_date = %s AND status = 'Scheduled';",
                (patient_id, date.today().strftime('%Y-%m-%d'))
            )
            
            connection.commit()
            return jsonify({"success": True})
    except Exception as e:
        if connection: connection.rollback()
        return jsonify({"error": str(e)}), 500
    finally:
        if connection:
            db_pool.release_connection(connection)


@app.route("/api/scan", methods=["POST"])
def parse_raw_prescription_text():
    data = request.get_json()
    unstructured_text = data.get("raw_text", "")
    if not unstructured_text.strip(): return jsonify({"success": True, "matched_medication_ids": [], "matched_brand_names": []})
    connection = None
    try:
        connection = db_pool.get_connection()
        with connection.cursor() as cursor:
            cursor.execute("SELECT medication_id, brand_name FROM medications;")
            all_meds = cursor.fetchall()
        matched_ids, matched_brands = [], []
        for med in all_meds:
            if re.search(r'\b' + re.escape(med['brand_name']) + r'\b', unstructured_text, re.IGNORECASE):
                matched_ids.append(med['medication_id'])
                matched_brands.append(med['brand_name'])
        return jsonify({"success": True, "matched_medication_ids": matched_ids, "matched_brand_names": matched_brands})
    except Exception as e: return jsonify({"error": str(e)}), 500
    finally:
        if connection: db_pool.release_connection(connection)


@app.route("/api/medications/search", methods=["GET"])
def search_medications():
    query = request.args.get("q", "").strip()
    if len(query) < 2: return jsonify([])
    connection = None
    try:
        connection = db_pool.get_connection()
        with connection.cursor() as cursor:
            cursor.execute("SELECT medication_id, brand_name FROM medications WHERE brand_name LIKE %s LIMIT 5;", (f"%{query}%",))
            return jsonify(cursor.fetchall())
    except Exception as e: return jsonify({"error": str(e)}), 500
    finally:
        if connection: db_pool.release_connection(connection)


if __name__ == "__main__":
    app.run(port=8000, debug=True)