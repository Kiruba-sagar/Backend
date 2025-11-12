from flask import request, jsonify, make_response
from flask_restful import Resource
from sqlalchemy.sql import text
from src.db.db_connection import byte_master_connection
from src.utils.utils import token_required
from src.utils.user_details import UserDetails, AuthError
import jwt
import logging
from datetime import datetime, date, timedelta

logger = logging.getLogger(__name__)

class Todo(Resource):
    method_decorators = [token_required]

    # ---------- Helper: Get status based on due date ----------
    def get_status_from_due_date(self, due_date_obj: date):
        today = date.today()
        tomorrow = today + timedelta(days=1)
        if due_date_obj == today:
            return "today"
        elif due_date_obj == tomorrow:
            return "tomorrow"
        else:
            return "backlog"

    # ---------- Add tasks ----------
    def post(self):
        """
        Add tasks for the logged-in user
        """
        try:
            user = UserDetails.get_current_user()
            candidate_id = str(user["candidate_id"])

            data = request.get_json() or {}
            if 'tasks' not in data or not isinstance(data['tasks'], list):
                return {"error": "Missing 'tasks' field or 'tasks' is not a list."}, 400

            tasks = data['tasks']

            with byte_master_connection() as session:
                transaction = session.begin()
                for task_data in tasks:
                    task_name = task_data.get("task")
                    due_date = task_data.get("due_date")
                    status = task_data.get("status")  # optional

                    if not task_name or not due_date:
                        transaction.rollback()
                        return {"error": "Task and due_date required for each item"}, 400

                    try:
                        due_date_obj = datetime.strptime(due_date, "%Y-%m-%d").date()
                    except ValueError:
                        transaction.rollback()
                        return {"error": f"Invalid date format for task '{task_name}'"}, 400

                    if not status:
                        status = self.get_status_from_due_date(due_date_obj)

                    insert_query = text("""
                        INSERT INTO todo_tasks (candidate_id, task, due_date, status)
                        VALUES (:candidate_id, :task, :due_date, :status)
                    """)
                    session.execute(insert_query, {
                        "candidate_id": candidate_id,
                        "task": task_name,
                        "due_date": due_date_obj,
                        "status": status
                    })

                transaction.commit()
            return {"message": f"{len(tasks)} task(s) added for {candidate_id}"}, 200

        except AuthError as ae:
            return {"error": str(ae)}, ae.code
        except jwt.ExpiredSignatureError:
            return {"error": "Token expired"}, 401
        except Exception as e:
            logger.exception("POST /todo error")
            return {"error": "Internal server error"}, 500

    # ---------- Get all tasks ----------
    def get(self):
        """
        Get tasks for logged-in user only
        """
        try:
            user = UserDetails.get_current_user()
            candidate_id = str(user["candidate_id"])

            with byte_master_connection() as session:
                query = text("""
                    SELECT id, task, due_date, status
                    FROM todo_tasks
                    WHERE candidate_id = :candidate_id
                    ORDER BY id ASC
                """)
                results = session.execute(query, {"candidate_id": candidate_id}).fetchall()

                data = [
                    {
                        "id": r[0],
                        "task": r[1],
                        "due_date": str(r[2]),
                        "status": r[3]
                    }
                    for r in results
                ]
            return make_response(jsonify(data), 200)

        except AuthError as ae:
            return {"error": str(ae)}, ae.code
        except jwt.ExpiredSignatureError:
            return {"error": "Token expired"}, 401
        except Exception as e:
            logger.exception("GET /todo error")
            return {"error": "Internal server error"}, 500

    # ---------- Delete single task ----------
    def delete(self, id):
        """
        Delete a single task if it belongs to the logged-in user
        """
        try:
            user = UserDetails.get_current_user()
            candidate_id = str(user["candidate_id"])

            with byte_master_connection() as session:
                transaction = session.begin()
                delete_query = text("""
                    DELETE FROM todo_tasks
                    WHERE id = :id AND candidate_id = :candidate_id
                """)
                result = session.execute(delete_query, {"id": id, "candidate_id": candidate_id})

                if result.rowcount == 0:
                    transaction.rollback()
                    return {"message": "Task not found or not authorized"}, 404

                transaction.commit()
                return {"message": "Task deleted successfully"}, 200

        except Exception as e:
            if 'transaction' in locals():
                transaction.rollback()
            logger.exception(f"Error deleting task {id}")
            return {"message": "Failed to delete the record."}, 500

    # ---------- Update status ----------
    def patch(self, id):
        """
        Update the status of a single task
        """
        try:
            user = UserDetails.get_current_user()
            candidate_id = str(user["candidate_id"])

            data = request.get_json() or {}
            status = data.get("status")
            if status not in ["backlog", "today", "tomorrow", "in-progress", "done"]:
                return {"error": "Invalid status"}, 400

            with byte_master_connection() as session:
                transaction = session.begin()
                update_query = text("""
                    UPDATE todo_tasks
                    SET status = :status
                    WHERE id = :id AND candidate_id = :candidate_id
                """)
                result = session.execute(update_query, {
                    "status": status,
                    "id": id,
                    "candidate_id": candidate_id
                })

                if result.rowcount == 0:
                    transaction.rollback()
                    return {"message": "Task not found or not authorized"}, 404

                transaction.commit()
                return {"message": "Status updated successfully"}, 200

        except Exception as e:
            if 'transaction' in locals():
                transaction.rollback()
            logger.exception(f"Error updating status for task {id}")
            return {"message": "Failed to update status."}, 500
